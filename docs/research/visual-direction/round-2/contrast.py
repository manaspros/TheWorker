"""Computes the contrast ratios of the round 2 and 3 mock-ups from the colours in their own CSS. Run: python contrast.py"""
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

# (what, front, back, least). None: no limit applies, printed so that it is not hidden.
def rows(back, up):
    return [("headline", "ink", back, 4.5), ("body text", "body", back, 4.5), ("quiet text", "soft", back, 4.5),
            ("passed", "pass", back, 4.5), ("focus ring", "focus", back, 3), ("main button shape", "solid", back, 3),
            ("second button text", "ink", up, 4.5), ("second button fill", up, back, None), ("divider", "line", back, None)]
COMMON = rows("bg", "up") + [("failed", "fail", "bg", 4.5), ("main button text", "solid-ink", "solid", 4.5),
    ("main button text, hover", "solid-ink", "solid-2", 4.5), ("composer hint", "soft", "up", 4.5),
    ("composer edge on page", "edge", "bg", 3), ("composer edge inside", "edge", "up", 3), ("stop sign", "ink", "up2", 3),
    ("clear yellow on page", "mark", "bg", "dark"), ("clear yellow on surface", "mark", "up", "dark"),
    ("soft yellow on page", "#f3d98b", "bg", "dark"), ("soft yellow on surface", "#f3d98b", "up", "dark"),
    ("edge round yellow, light", "#000", "mark", "light"), ("edge round soft yellow, light", "#000", "#f3d98b", "light")]
FRONT = [(f"front sheet: {w}", f, b, n) for w, f, b, n in rows("s3", "s4") if w != "divider"] + [
    ("front sheet: yellow", "mark", "s3", "dark"), ("front sheet: soft yellow", "#f3d98b", "s3", "dark"),
    ("front sheet: composer edge", "edge", "s3", 3),
    ("back sheet: quiet text", "soft", "s1", 4.5), ("middle sheet: quiet text", "soft", "s2", 4.5),
    ("front sheet on page", "s3", "bg", None)]
bad = 0
LINE = [("start of the line", "edge", "bg", 3), ("live line", "live", "bg", 3)]
for name, extra in {"d-mix": LINE + FRONT, "a-the-line": LINE, "b-headline": [], "c-the-desk": FRONT}.items():
    css = (HERE / f"{name}.html").read_text("utf-8")
    get = lambda sel: dict(re.findall(r"--([\w-]+):(#[0-9a-f]{3,6})\b", re.search(re.escape(sel) + r"\{(.*?)\}", css, re.S)[1]))
    dark = get(":root"); themes = {"dark": dark, "light": {**dark, **get(":root[data-theme=light]")}}
    print(f"\n{name}\n{'':36}{'dark':>8}{'light':>8}  least")
    for what, f, b, least in COMMON + extra:
        r = {k: ratio(t.get(f, f), t.get(b, b)) for k, t in themes.items()}
        test = [r[least]] if isinstance(least, str) else list(r.values())
        need = 3 if isinstance(least, str) else least
        fail = need and min(test) < need; bad += bool(fail)
        note = f"3, {least} only" if isinstance(least, str) else least or "none"
        print(f"{what:36}{r['dark']:8.2f}{r['light']:8.2f}  {note}{'  FAIL' if fail else ''}")
print("\nFAILURES:", bad)
