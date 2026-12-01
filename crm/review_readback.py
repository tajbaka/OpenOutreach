"""Pure native Sheet readback verification for the contextual review runner.

No I/O or completion decisions. The runner supplies the reviewed expected
snapshot and value edits, mapped by stable row identity to final coordinates.
"""

import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ValueEdit:
    sheet_id: int
    row_index: int
    column_index: int
    before: Mapping
    value: Mapping
    # Explicit plan intent: replace the whole-cell link with the new literal
    # URL, or remove it when replacing a URL with multiple lines of links.
    replace_literal_link: bool = False


_DERIVED_CELL_FIELDS = {"formattedValue", "effectiveValue", "effectiveFormat", "hyperlink"}


def _native_document(document, coordinates):
    result = deepcopy({k: v for k, v in document.items() if k != "sheets"})
    result["sheets"] = []
    cells = {}
    sheet_ids = set()
    for sheet in document["sheets"]:
        sheet_id = sheet["properties"]["sheetId"]
        if sheet_id in sheet_ids:
            raise ValueError("Duplicate sheet identity in readback")
        sheet_ids.add(sheet_id)
        native_sheet = deepcopy({k: v for k, v in sheet.items() if k != "data"})
        result["sheets"].append(native_sheet)
        if "data" not in sheet:
            continue
        native_sheet["data"] = []
        for grid in sheet["data"]:
            native_grid = deepcopy({k: v for k, v in grid.items() if k != "rowData"})
            native_sheet["data"].append(native_grid)
            if "rowData" not in grid:
                continue
            native_grid["rowData"] = []
            for row_offset, row in enumerate(grid["rowData"]):
                native_row = deepcopy({k: v for k, v in row.items() if k != "values"})
                native_grid["rowData"].append(native_row)
                if "values" not in row:
                    continue
                native_row["values"] = []
                for column_offset, cell in enumerate(row["values"]):
                    native_cell = deepcopy({
                        k: v for k, v in cell.items() if k not in _DERIVED_CELL_FIELDS
                    })
                    native_row["values"].append(native_cell)
                    key = (
                        sheet_id,
                        grid.get("startRow", 0) + row_offset,
                        grid.get("startColumn", 0) + column_offset,
                    )
                    if key in coordinates:
                        if key in cells:
                            raise ValueError("Overlapping readback ranges for a value edit")
                        cells[key] = native_cell
    if cells.keys() != coordinates:
        raise ValueError("A planned value edit is missing from the readback ranges")
    return result, cells


def _literal(value):
    if set(value) == {"stringValue"} and isinstance(value["stringValue"], str):
        return value["stringValue"]
    return None


def _http_url(value):
    if not isinstance(value, str) or not value or any(c.isspace() or ord(c) < 32 for c in value):
        return False
    try:
        parsed = urlsplit(value)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
    except ValueError:
        return False


def _replace_literal_link(cell, edit):
    old = _literal(edit.before.get("userEnteredValue", {}))
    new = _literal(edit.value)
    before_format = edit.before.get("userEnteredFormat", {})
    text_format = before_format.get("textFormat", {})
    old_link = text_format.get("link", {})
    if (
        not _http_url(old) or new is None or old == new
        or set(old_link) != {"uri"} or not _http_url(old_link["uri"])
        or cell.get("userEnteredFormat") != before_format
        or edit.before.get("textFormatRuns") or cell.get("textFormatRuns")
    ):
        raise ValueError("Literal-link replacement lacks a matching value-only preimage")
    target = cell["userEnteredFormat"]["textFormat"]
    if _http_url(new):
        target["link"] = {"uri": new}
    elif "\n" in new and len(re.findall(r"https?://\S+", new)) >= 2:
        target.pop("link")
    else:
        raise ValueError("Literal-link replacement requires a URL or multiline links")


def verify_native_readback(
    expected: Mapping, actual: Mapping, *, value_edits: Sequence[ValueEdit] = ()
) -> dict:
    """Require exact native equality, allowing only planned API representations.

    ``expected`` is independently simulated from the approved requests, never
    copied from observed readback. Edits use zero-based *final* coordinates;
    ``before`` is the same identity's cell immediately before its value write.
    Pass no edits for the preflight human-edit comparison. All other native
    fields, including sheet/row properties, IDs, formulas and rich text, stay
    exact. Returns only aggregate normalization counts, never completion flags.
    """
    coordinates = {(e.sheet_id, e.row_index, e.column_index) for e in value_edits}
    if len(coordinates) != len(value_edits):
        raise ValueError("Value edits must be coalesced by final cell identity")
    wanted, expected_cells = _native_document(expected, coordinates)
    observed, actual_cells = _native_document(actual, coordinates)
    counts = {"empty_string_omissions": 0, "literal_link_updates": 0}
    for edit in value_edits:
        key = (edit.sheet_id, edit.row_index, edit.column_index)
        cell, readback = expected_cells[key], actual_cells[key]
        if cell.get("userEnteredValue") != edit.value:
            raise ValueError("Value edit does not match the independently planned snapshot")
        if edit.value == {"stringValue": ""} and "userEnteredValue" not in readback:
            cell.pop("userEnteredValue")
            counts["empty_string_omissions"] += 1
        if edit.replace_literal_link:
            _replace_literal_link(cell, edit)
            counts["literal_link_updates"] += 1
    if wanted != observed:
        raise ValueError("Native readback differs from the reviewed plan")
    return counts
