"""The style and the small HTML pieces of the eval set review page.

The page uses the colors of the `watch` page and loads no font. Each function escapes its text, and only `bullets` takes HTML.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from html import escape

PREVIEW = 110
_CODE = re.compile(r"`([^`\n]+)`")
STYLE = """
:root {
  color-scheme: light;
  --page: #f6f8fb; --surface: #fff; --ink: #172033; --muted: #556179;
  --line: #dbe1ea; --accent: #2459a6; --tint: #edf3fc; --bad: #fff0ea; --zero: #a63822;
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --page: #101722; --surface: #1a2432; --ink: #eaf0f8; --muted: #b5c1d3;
    --line: #354358; --accent: #94bcff; --tint: #24354d; --bad: #3b2929; --zero: #ffae9a;
  }
}
html { background: var(--page); }
body { max-width: 960px; margin: 0 auto; padding: 28px 24px 64px; color: var(--ink);
  font: 16px/1.55 Inter, system-ui, sans-serif; overflow-wrap: anywhere; }
header, section, nav { margin: 0 0 18px; padding: 22px 26px; border: 1px solid var(--line);
  border-radius: 10px; background: var(--surface); }
h1 { margin: 4px 0 8px; font-size: 1.7rem; line-height: 1.2; text-wrap: balance; }
h2 { margin: 0 0 12px; font-size: 1.2rem; }
h3 { margin: 18px 0 8px; font-size: 1.05rem; }
p { margin: 0 0 10px; }
ul, ol { margin: 0 0 10px; padding-left: 1.3em; }
li { margin: 0 0 4px; }
a { color: var(--accent); }
code, pre { font: .88em/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
code { padding: 1px 4px; border-radius: 4px; background: var(--tint); }
pre { margin: 0 0 10px; padding: 12px 14px; border-radius: 6px; background: var(--tint); white-space: pre-wrap; }
.rules { font-size: .8em; }
.meta, .count { color: var(--muted); }
.count { font-size: .9rem; font-weight: 400; }
.state { margin: 0; color: var(--accent); font-weight: 700; }
.changed .state, .gap { color: var(--zero); }
.hash { margin-top: 14px; }
.request { white-space: pre-wrap; }
.choices { padding: 0; list-style: none; }
.choices li { padding: 10px 0; border-top: 1px solid var(--line); }
.choices span { display: block; }
nav p { margin: 0 0 6px; }
dl { margin: 0; }
dl > div { display: grid; grid-template-columns: 150px minmax(0, 1fr); gap: 20px;
  padding: 14px 0 4px; border-top: 1px solid var(--line); }
dt { color: var(--muted); font-weight: 600; }
dd { margin: 0; }
.more { margin-top: 6px; border-top: 1px solid var(--line); }
details { margin: 0 0 8px; }
details[open] { padding-left: 14px; border-left: 3px solid var(--line); }
summary { margin: 0 0 6px; padding: 4px 0; color: var(--accent); cursor: pointer; }
summary:focus-visible, a:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }
@media (max-width: 640px) {
  body { padding: 12px 12px 36px; }
  header, section, nav { padding: 16px; }
  dl > div { grid-template-columns: minmax(0, 1fr); gap: 4px; }
}
@media print { details { break-inside: avoid; } }
"""


def text(value: object) -> str:
    """Escape `value`, then show each span in backquotes as code."""
    return _CODE.sub(r"<code>\1</code>", escape(str(value)))


def p(value: object, name: str = "") -> str:
    return f'<p class="{name}">{text(value)}</p>' if name else f"<p>{text(value)}</p>"


def bullets(items: Iterable[str]) -> str:
    """Return a list of items that are HTML already."""
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


def points(items: Iterable[object]) -> str:
    return bullets(text(item) for item in items)


def fold(summary: str, body: str) -> str:
    """Hide the HTML `body` behind one line of text."""
    return f"<details><summary>{text(summary)}</summary>{body}</details>"


def count(number: int, one: str, many: str = "") -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def preview(value: object) -> str:
    flat = " ".join(str(value).split())
    return flat if len(flat) <= PREVIEW else flat[:PREVIEW - 1] + "…"
