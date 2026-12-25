"""Computes every contrast ratio of the three mock-ups from the colours in their own CSS. Run: python contrast.py"""
import pathlib, re

HERE = pathlib.Path(__file__).parent

def light(h):
    h = h.lstrip("#"); h = "".join(c * 2 for c in h) if len(h) == 3 else h
    v = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    v = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]

def ratio(a, b):
    a, b = sorted((light(a), light(b)), reverse=True)
    return (a + 0.05) / (b + 0.05)

# (what, front, back, least). None: decoration, no limit, printed so it is not hidden.
COMMON = [("text", "ink", "bg", 4.5), ("quiet text", "soft", "bg", 4.5), ("text on yellow", "mark-ink", "mark", 4.5),
          ("passed", "pass", "bg", 4.5), ("failed", "fail", "bg", 4.5), ("main button text", "solid-ink", "solid", 4.5),
          ("main button shape", "solid", "bg", 3), ("control edge", "edge", "bg", 3), ("focus ring", "focus", "bg", 3),
          ("yellow on page", "mark", "bg", None), ("divider", "line", "bg", None)]
EXTRA = {"1-the-line": [("live line and node", "live", "bg", 3), ("edge of yellow parts", "mark-edge", "bg", 3)],
         "2-lit": [("edge of yellow band", "mark-edge", "bg", 3), ("focus ring on yellow", "#000", "mark", 3)],
         "3-tickets": [("ticket text", "sheet-ink", "sheet", 4.5), ("ticket quiet text", "sheet-soft", "sheet", 4.5),
                       ("ticket passed", "sheet-pass", "sheet", 4.5), ("ticket control edge", "sheet-edge", "sheet", 3),
                       ("ticket on page", "sheet", "bg", 3), ("stub beside ticket", "mark", "sheet", None),
                       ("focus ring on yellow", "#000", "mark", 3)]}
bad = 0
for name, extra in EXTRA.items():
    css = (HERE / f"{name}.html").read_text("utf-8")
    get = lambda sel: dict(re.findall(r"--([\w-]+):(#[0-9a-f]{3,6})\b", re.search(re.escape(sel) + r"\{(.*?)\}", css, re.S)[1]))
    dark = get(":root"); themes = {"dark": dark, "light": {**dark, **get(":root[data-theme=light]")}}
    print(f"\n{name}\n{'':24}{'dark':>8}{'light':>8}  least")
    for what, f, b, least in COMMON + extra:
        r = [ratio(t.get(f, f), t.get(b, b)) for t in themes.values()]
        fail = least and min(r) < least; bad += bool(fail)
        print(f"{what:24}{r[0]:8.2f}{r[1]:8.2f}  {least or 'none'}{'  FAIL' if fail else ''}")
print("\nFAILURES:", bad)
