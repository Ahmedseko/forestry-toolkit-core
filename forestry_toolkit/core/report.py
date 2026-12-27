"""One-file HTML reports: no scripts, no external resources, readable in light and dark mode and in print."""
from datetime import datetime, timezone
from html import escape

_CSS = """
:root{--ink:#1c1e1c;--soft:#5b615d;--line:#d9ddd9;--paper:#fff;--bar:#1f7a4d}
@media(prefers-color-scheme:dark){:root{--ink:#eceeec;--soft:#a5aca7;--line:#3a403c;--paper:#1a1c1a;--bar:#3f9e6b}}
body{font:14px/1.5 system-ui,"Segoe UI",sans-serif;color:var(--ink);background:var(--paper);max-width:900px;
margin:24px auto;padding:0 16px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px}p{margin:6px 0;max-width:75ch}
table{border-collapse:collapse;margin:8px 0;font-variant-numeric:tabular-nums}
th,td{padding:4px 12px 4px 0;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{color:var(--soft);font-weight:600}td.n,th.n{text-align:right}.soft{color:var(--soft);font-size:12px}
.note{border-left:3px solid var(--bar);padding:2px 0 2px 12px}svg text{fill:var(--ink);font-size:12px}
svg rect{fill:var(--bar)}footer{margin-top:32px;border-top:1px solid var(--line);padding-top:8px}
"""


def fmt(value, digits=2):
    """Number with a thousands separator, '-' for missing."""
    if value is None or value != value:
        return "-"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    return f"{value:,}" if isinstance(value, int) else f"{value:,.{digits}f}"


class Report:
    """Collect parts in order, then save(). All text is escaped."""

    def __init__(self, title, subtitle=""):
        self.title, self.subtitle, self._parts = title, subtitle, []

    def heading(self, text):
        self._parts.append(f"<h2>{escape(text)}</h2>")

    def text(self, text, note=False):
        self._parts.append(f"<p{' class=note' if note else ''}>{escape(text)}</p>")

    def facts(self, pairs, digits=2):
        """Two-column table of (label, value)."""
        body = "".join(f"<tr><th>{escape(str(k))}</th><td class=n>{escape(fmt(v, digits))}</td></tr>" for k, v in pairs)
        self._parts.append(f"<table>{body}</table>")

    def table(self, header, rows, digits=2):
        rows = [list(r) for r in rows]
        numeric = [bool(rows) and all(isinstance(r[i], (int, float, type(None))) for r in rows) for i in range(len(header))]
        mark = [" class=n" if n else "" for n in numeric]
        head = "".join(f"<th{m}>{escape(str(h))}</th>" for h, m in zip(header, mark))
        body = "".join("<tr>" + "".join(f"<td{m}>{escape(fmt(v, digits))}</td>" for v, m in zip(r, mark)) + "</tr>"
                       for r in rows)
        self._parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")

    def bars(self, pairs, label, unit="", digits=1):
        """Horizontal bars of (name, value >= 0), in the given order. Follow it with the same numbers in a table."""
        pairs = [(str(n), float(v)) for n, v in pairs]
        top = max((v for _, v in pairs), default=0) or 1
        out = []
        for i, (name, value) in enumerate(pairs):
            y, width, tip = i * 24, 460 * value / top, f"{name}: {fmt(value, digits)} {unit}".strip()
            short = name if len(name) <= 24 else name[:23] + "…"
            out.append(f"<g><title>{escape(tip)}</title><text x=172 y={y + 15} text-anchor=end>{escape(short)}</text>"
                       f"<rect x=180 y={y + 3} width={max(width, 1):.1f} height=16 rx=3 />"
                       f"<text x={188 + width:.1f} y={y + 15}>{escape(fmt(value, digits))}</text></g>")
        self._parts.append(f'<svg role=img aria-label="{escape(label)}" width=720 height={len(pairs) * 24 + 4} '
                           f'viewBox="0 0 720 {len(pairs) * 24 + 4}">{"".join(out)}</svg>'
                           f"<p class=soft>{escape(label)}{escape(f' ({unit})' if unit else '')}</p>")

    def html(self, footer=""):
        now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %z")
        subtitle = f"<p class=soft>{escape(self.subtitle)}</p>" if self.subtitle else ""
        return (f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>{escape(self.title)}</title>"
                f"<style>{_CSS}</style></head><body><h1>{escape(self.title)}</h1>{subtitle}{''.join(self._parts)}"
                f"<footer class=soft>{escape(footer)}{' · ' if footer else ''}{now}</footer></body></html>")

    def save(self, path, footer=""):
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.html(footer))
