from copy import deepcopy
from dataclasses import replace

import pytest

from crm.review_readback import ValueEdit, verify_native_readback


def link_cell(value, target=None):
    return {
        "userEnteredValue": {"stringValue": value},
        "userEnteredFormat": {
            "wrapStrategy": "WRAP",
            "textFormat": {"bold": True, "link": {"uri": target or value}},
        },
        "note": "Operator note",
        "dataValidation": {"strict": True},
    }


@pytest.fixture
def review():
    # Synthetic reproduction of the five differences in the blocked readback:
    # two omitted empty strings, two removed links and one replaced URL target.
    # The second preimage also has an existing stale whole-cell target.
    before = [
        link_cell("https://example.test/old-a"),
        link_cell("https://example.test/old-b", "https://example.test/stale-b"),
        link_cell("https://example.test/old-c"),
        {"userEnteredFormat": {"wrapStrategy": "WRAP"}},
        {"userEnteredFormat": {"wrapStrategy": "WRAP"}},
    ]
    new = [
        "1. https://example.test/a\n2. https://example.test/b",
        "1. https://example.test/c\n2. https://example.test/d",
        "https://example.test/new-c", "", "",
    ]
    cells = deepcopy(before)
    for cell, value in zip(cells, new):
        cell["userEnteredValue"] = {"stringValue": value}
    cells.append({"userEnteredValue": {"stringValue": "stable-row-id"}})
    expected = {
        "spreadsheetId": "synthetic-workbook",
        "sheets": [{
            "properties": {"sheetId": 7, "title": "Actions"},
            "data": [{
                "startRow": 4, "startColumn": 2,
                "rowData": [{"values": cells}],
                "rowMetadata": [{"pixelSize": 84}],
            }],
            "basicFilter": {"range": {"sheetId": 7}},
        }] + [{"properties": {"sheetId": i, "title": f"Protected {i}"},
               "data": [{"rowData": [{"values": [link_cell("https://example.test/keep")]}]}]}
              for i in range(8, 13)],
    }
    actual = deepcopy(expected)
    actual_cells = actual["sheets"][0]["data"][0]["rowData"][0]["values"]
    for cell in actual_cells[:2]:
        cell["userEnteredFormat"]["textFormat"].pop("link")
    actual_cells[2]["userEnteredFormat"]["textFormat"]["link"] = {"uri": new[2]}
    for cell in actual_cells[3:5]:
        cell.pop("userEnteredValue")
    edits = [ValueEdit(7, 4, 2 + i, before[i], {"stringValue": new[i]}, i < 3)
             for i in range(5)]
    return expected, actual, edits


def test_five_api_representation_changes_pass_without_mutating_inputs(review):
    expected, actual, edits = review
    saved = deepcopy(review)
    result = verify_native_readback(expected, actual, value_edits=edits)
    assert result == {"empty_string_omissions": 2, "literal_link_updates": 3}
    assert verify_native_readback(expected, actual, value_edits=edits) == result
    assert review == saved
    assert "passed" not in result  # Source/lock/identity gates belong to the runner.


def test_preflight_does_not_allow_post_write_normalization(review):
    expected, actual, _ = review
    assert verify_native_readback(expected, deepcopy(expected)) == {
        "empty_string_omissions": 0, "literal_link_updates": 0,
    }
    with pytest.raises(ValueError, match="differs"):
        verify_native_readback(expected, actual)


@pytest.mark.parametrize("change", [
    "value", "formula", "note", "validation", "format", "rich_text", "row_id",
    "height", "filter", "sheet_id", "sheet_order", "protected_link", "missing_tab",
    "wrong_link", "stale_link", "missing_link", "extra_native_field",
])
def test_unexplained_native_changes_still_block(review, change):
    expected, actual, edits = review
    sheet = actual["sheets"][0]
    cells = sheet["data"][0]["rowData"][0]["values"]
    if change == "value":
        cells[0]["userEnteredValue"] = {"stringValue": "Changed action"}
    elif change == "formula":
        cells[3]["userEnteredValue"] = {"formulaValue": '=IF(TRUE,"","")'}
    elif change == "note":
        cells[0]["note"] = "Changed note"
    elif change == "validation":
        cells[0]["dataValidation"]["strict"] = False
    elif change == "format":
        cells[0]["userEnteredFormat"]["textFormat"]["bold"] = False
    elif change == "rich_text":
        cells[0]["textFormatRuns"] = [{"startIndex": 0, "format": {"bold": True}}]
    elif change == "row_id":
        cells[5]["userEnteredValue"] = {"stringValue": "other-row-id"}
    elif change == "height":
        sheet["data"][0]["rowMetadata"][0]["pixelSize"] = 83
    elif change == "filter":
        sheet["basicFilter"] = {}
    elif change == "sheet_id":
        sheet["properties"]["sheetId"] = 99
    elif change == "sheet_order":
        actual["sheets"].reverse()
    elif change == "protected_link":
        actual["sheets"][1]["data"][0]["rowData"][0]["values"][0]["userEnteredFormat"]["textFormat"].pop("link")
    elif change == "missing_tab":
        actual["sheets"].pop()
    elif change in {"wrong_link", "stale_link"}:
        target = "https://example.test/wrong" if change == "wrong_link" else "https://example.test/old-c"
        cells[2]["userEnteredFormat"]["textFormat"]["link"] = {"uri": target}
    elif change == "missing_link":
        cells[2]["userEnteredFormat"]["textFormat"].pop("link")
    else:
        cells[0]["unknownNativeProperty"] = True
    with pytest.raises(ValueError):
        verify_native_readback(expected, actual, value_edits=edits)


@pytest.mark.parametrize("bad_value", [{"numberValue": 0}, {"boolValue": False},
                                       {"formulaValue": '=""'}, {"stringValue": " "}])
def test_only_literal_empty_strings_may_be_omitted(review, bad_value):
    expected, actual, edits = review
    expected["sheets"][0]["data"][0]["rowData"][0]["values"][3]["userEnteredValue"] = bad_value
    edits[3] = replace(edits[3], value=bad_value)
    with pytest.raises(ValueError, match="differs"):
        verify_native_readback(expected, actual, value_edits=edits)


def test_link_normalization_requires_explicit_reviewed_intent(review):
    expected, actual, edits = review
    edits[1] = replace(edits[1], replace_literal_link=False)
    with pytest.raises(ValueError, match="differs"):
        verify_native_readback(expected, actual, value_edits=edits)


@pytest.mark.parametrize("bad_preimage", ["label", "formula", "rich_text", "format"])
def test_cannot_normalize_custom_or_rich_text_links(review, bad_preimage):
    expected, actual, edits = review
    before = deepcopy(edits[0].before)
    if bad_preimage == "label":
        before["userEnteredValue"] = {"stringValue": "Click here"}
    elif bad_preimage == "formula":
        before["userEnteredValue"] = {"formulaValue": '=HYPERLINK("https://example.test/old-a")'}
    elif bad_preimage == "rich_text":
        before["textFormatRuns"] = [{"startIndex": 0}]
    else:
        before["userEnteredFormat"]["textFormat"]["bold"] = False
    edits[0] = replace(edits[0], before=before)
    with pytest.raises(ValueError, match="preimage"):
        verify_native_readback(expected, actual, value_edits=edits)


@pytest.mark.parametrize("bad_plan", ["duplicate", "missing", "wrong_value", "wrong_sheet"])
def test_plan_must_match_final_coordinates_and_values(review, bad_plan):
    expected, actual, edits = review
    if bad_plan == "duplicate":
        edits.append(edits[0])
    elif bad_plan == "missing":
        edits[0] = replace(edits[0], row_index=999)
    elif bad_plan == "wrong_sheet":
        edits[0] = replace(edits[0], sheet_id=999)
    else:
        edits[0] = replace(edits[0], value={"stringValue": "wrong"})
    with pytest.raises(ValueError):
        verify_native_readback(expected, actual, value_edits=edits)


def test_only_cell_derived_fields_are_ignored(review):
    expected, actual, edits = review
    cell = actual["sheets"][0]["data"][0]["rowData"][0]["values"][0]
    cell.update(formattedValue="Rendered", effectiveValue={"stringValue": "Rendered"},
                effectiveFormat={"textFormat": {"bold": True}}, hyperlink="derived")
    verify_native_readback(expected, actual, value_edits=edits)
    # The same key in metadata must not be recursively stripped.
    actual["sheets"][0]["properties"]["hyperlink"] = "unexpected"
    with pytest.raises(ValueError, match="differs"):
        verify_native_readback(expected, actual, value_edits=edits)


@pytest.mark.parametrize("bad_value", [
    {"stringValue": "Display label"},
    {"stringValue": "One link\nhttps://example.test/one"},
    {"formulaValue": '=HYPERLINK("https://example.test/new")'},
])
def test_link_replacement_cannot_expand_to_other_value_types(review, bad_value):
    expected, actual, edits = review
    expected["sheets"][0]["data"][0]["rowData"][0]["values"][0]["userEnteredValue"] = bad_value
    edits[0] = replace(edits[0], value=bad_value)
    with pytest.raises(ValueError):
        verify_native_readback(expected, actual, value_edits=edits)


@pytest.mark.parametrize("duplicate", ["sheet", "range"])
def test_ambiguous_readback_locations_block(review, duplicate):
    expected, actual, edits = review
    if duplicate == "sheet":
        actual["sheets"].append(deepcopy(actual["sheets"][0]))
    else:
        sheet = actual["sheets"][0]
        sheet["data"].append(deepcopy(sheet["data"][0]))
    with pytest.raises(ValueError, match="Duplicate|Overlapping"):
        verify_native_readback(expected, actual, value_edits=edits)
