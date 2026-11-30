"""Static configuration for the campaign dashboard. Hard-coded; no project imports."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Mailbox:
    key: str
    addresses: tuple[str, ...]
    operators: tuple[str, ...]
    token_env: str


MAILBOXES: dict[str, Mailbox] = {
    "arian_boundera": Mailbox(
        key="arian_boundera",
        addresses=(
            "ariant@boundera.io",
            "leili@boundera.io",
            "ariant@getboundera.com",
            "leili@getboundera.com",
        ),
        operators=("Arian", "Leili"),
        token_env="GMAIL_READONLY_REFRESH_TOKEN_ARIAN_BOUNDERA",
    ),
    "eddy_boundera": Mailbox(
        key="eddy_boundera",
        addresses=(
            "eddy@boundera.io",
            "athena@boundera.io",
            "eddy@getboundera.com",
            "athena@getboundera.com",
        ),
        operators=("Athena", "Chuka", "Eddy"),
        token_env="GMAIL_READONLY_REFRESH_TOKEN_EDDY_BOUNDERA",
    ),
}

BACKFILL_START = date(2026, 9, 1)
RESCAN_OVERLAP_DAYS = 2
REFRESH_COOLDOWN_SECONDS = 120
SCAN_STALE_SECONDS = 600
MAX_NEW_MESSAGES_PER_SCAN = 400
MATCH_TOLERANCE_MINUTES = 5
