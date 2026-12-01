"""The two HTML documents. Data is rendered with textContent only, never as markup.

The board page is kept as three files in `assets/` and inlined here once at import, so
the page loads nothing from anywhere and the inline-only content security policy holds.
"""

from pathlib import Path

_ASSETS = Path(__file__).resolve().parent / "assets"


def _asset(name: str) -> str:
    return (_ASSETS / name).read_text(encoding="utf-8")


def _board_page() -> str:
    shell, css, js = _asset("board.html"), _asset("board.css"), _asset("board.js")
    for marker in ("/*BOARD_CSS*/", "/*BOARD_JS*/"):
        if shell.count(marker) != 1:
            raise RuntimeError(f"board.html must contain {marker} exactly once")
    if "</script" in js.lower() or "</style" in css.lower():
        raise RuntimeError("an asset closes its own inline element")
    return shell.replace("/*BOARD_CSS*/", css).replace("/*BOARD_JS*/", js)


APP_HTML = _board_page()

LOGIN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Campaign dashboard</title>
<style>
:root{color-scheme:light dark}
body{margin:0;background:#f9f9f7;color:#0b0b0b;font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
@media (prefers-color-scheme:dark){body{background:#0d0d0d;color:#f0efec}}
form{display:flex;flex-direction:column;gap:12px;max-width:320px;margin:20vh auto 0;padding:0 16px}
h1{font-size:20px;margin:0}
label{display:flex;flex-direction:column;gap:4px;font-size:13px}
input,button{font:inherit;padding:8px 10px;border:1px solid rgba(127,127,127,.35);border-radius:8px}
button{background:#2a78d6;color:#fff;border-color:#2a78d6;cursor:pointer}
.err{color:#d03b3b}
</style></head><body><main>
<form method="post" action="?action=login">
<h1>Campaign dashboard</h1>
<!--msg-->
<label>Password<input type="password" name="password" autocomplete="current-password" required autofocus></label>
<button type="submit">Sign in</button>
</form></main></body></html>"""

LOGIN_FAILED_HTML = LOGIN_HTML.replace("<!--msg-->", '<p class="err">That password is not right.</p>')
