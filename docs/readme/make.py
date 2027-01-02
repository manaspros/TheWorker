"""Draws the pictures of the README, each for dark and for light pages.

    uv run --no-project --with fonttools --with brotli --with pillow python docs/readme/make.py

The numbers of the simulated day and of code mode are read from harness/bench/results. The others
come from harness/docs/evidence/verify.md and harness/bench/README.md: change them here when they
change there. A test in tests/bench_day compares the README and the pictures with the stored results.
"""

import base64
import io
import json
import re
from html import escape
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from PIL import ImageFont

HERE = Path(__file__).parent
FONTS = HERE.parents[1] / "harness/desktop/app/fonts"
FILES = {
    "H": FONTS / "hanken-grotesk-latin-wght-normal.woff2",
    "M": FONTS / "geist-mono-latin-wght-normal.woff2",
}
THEMES = {
    "dark": dict(bg="#000000", up="#111110", line="#2e2e2c", ink="#ffffff", soft="#a8a8a3", dot="#ffd400", ring="#ffd400", bad="#ff6b5e"),
    "light": dict(bg="#ffffff", up="#f6f6f3", line="#d6d6d2", ink="#0b0b0a", soft="#5c5c58", dot="#ffd400", ring="#0b0b0a", bad="#c23616"),
}


def plain(name):
    font = TTFont(FILES[name])
    font.flavor = None
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()


RAW = {name: plain(name) for name in FILES}
SIZES = {}


def width(text, size, weight=400, font="H"):
    key = (font, weight)
    if key not in SIZES:
        SIZES[key] = ImageFont.truetype(io.BytesIO(RAW[font]), 100)
        SIZES[key].set_variation_by_axes([weight])
    return SIZES[key].getlength(text) * size / 100


def lines(text, size, room, weight=400):
    out = [""]
    for word in text.split():
        longer = f"{out[-1]} {word}".strip()
        if width(longer, size, weight) > room and out[-1]:
            out.append(word)
        else:
            out[-1] = longer
    return out


def embedded(name, letters):
    font = TTFont(io.BytesIO(RAW[name]))
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = ["kern", "liga"]
    cut = subset.Subsetter(options)
    cut.populate(text="".join(sorted(letters)))
    cut.subset(font)
    font.flavor = "woff2"
    out = io.BytesIO()
    font.save(out)
    return base64.b64encode(out.getvalue()).decode()


class Picture:
    def __init__(self, w, h, about, theme):
        self.w, self.h, self.about, self.c = w, h, about, THEMES[theme]
        self.parts, self.letters = [], {"H": set(), "M": set()}
        self.box(0.5, 0.5, w - 1, h - 1, 14, self.c["bg"], self.c["line"])

    def box(self, x, y, w, h, r, fill="none", stroke="none"):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}"/>')

    def path(self, d, colour="line", dash="", wide=1.5):
        dash = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(f'<path d="{d}" fill="none" stroke="{self.c[colour]}" stroke-width="{wide}"{dash}/>')

    def tip(self, x, y, way="right"):
        dx, dy = {"right": (-6, 4), "left": (6, 4), "up": (4, 6), "down": (4, -6)}[way]
        ends = [(x + dx, y - dy), (x + dx, y + dy)] if way in ("right", "left") else [(x - dx, y + dy), (x + dx, y + dy)]
        (a, b), (c, d) = ends
        self.path(f"M{a} {b}L{x} {y}L{c} {d}", "soft")

    def node(self, x, y, kind="open"):
        fill, stroke = {
            "open": (self.c["bg"], self.c["ink"]),
            "full": (self.c["ink"], self.c["ink"]),
            "bad": (self.c["bad"], self.c["bad"]),
            "mark": (self.c["dot"], self.c["ring"]),
        }[kind]
        self.parts.append(f'<circle cx="{x}" cy="{y}" r="4.5" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')

    def text(self, x, y, text, size, colour="ink", weight=400, font="H", anchor="start"):
        self.letters[font] |= set(text)
        self.parts.append(
            f'<text x="{x}" y="{y}" class="{font}" font-size="{size}" font-weight="{weight}" fill="{self.c[colour]}"'
            f' text-anchor="{anchor}">{escape(text)}</text>'
        )

    def block(self, x, y, text, size, room, colour="soft", weight=400, step=1.45):
        rows = lines(text, size, room, weight)
        for i, row in enumerate(rows):
            self.text(x, round(y + i * size * step, 1), row, size, colour, weight)
        return y + len(rows) * size * step

    def svg(self):
        faces = "".join(
            f'@font-face{{font-family:"TW{n}";font-weight:100 900;src:url(data:font/woff2;base64,{embedded(n, used)}) format("woff2")}}'
            for n, used in self.letters.items() if used
        )
        rest = '.H{font-family:"TWH",system-ui,"Segoe UI",Helvetica,Arial,sans-serif}.M{font-family:"TWM",ui-monospace,Consolas,monospace}'
        about = escape(self.about, quote=True)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}"'
            f' role="img" aria-label="{about}"><title>{about}</title><style>{faces}{rest}</style>{"".join(self.parts)}</svg>\n'
        )


def hero(theme):
    p = Picture(880, 292, "TheWorker. Give a job to an agent and get it back proven.", theme)
    p.text(36, 92, "TheWorker", 54, weight=650)
    y = p.block(38, 134, "Give a job to an agent and get it back proven.", 21, 300, "ink", 500, 1.3)
    p.block(38, y + 10, "It runs Claude Code, Codex, your own model or any command, and keeps going until checks that you chose have passed.", 15, 395)
    p.path("M604 52V242")
    rows = [
        ("09:00", "open", "Make the tests pass", "ink", 600),
        ("09:01", "full", "Claude Code works in the folder", "soft", 400),
        ("09:07", "bad", "pytest failed: 2 of 41", "bad", 400),
        ("09:12", "full", "It starts again by itself", "soft", 400),
        ("09:16", "mark", "Checks passed. Proven done", "ink", 600),
    ]
    for i, (at, kind, text, colour, weight) in enumerate(rows):
        y = 52 + i * 47.5
        p.text(588, y + 4.5, at, 12, "soft", font="M", anchor="end")
        p.node(604, y, kind)
        p.text(622, y + 5, text, 15, colour, weight)
    return p


def loop(theme):
    p = Picture(880, 262, "How a task runs: you give a goal and checks, an engine works, your checks decide.", theme)

    def step(x, title, small, w=176):
        p.box(x, 46, w, 84, 10, p.c["up"], p.c["line"])
        p.text(x + 16, 75, title, 16, weight=600)
        p.block(x + 16, 97, small, 12.5, w - 28, step=1.4)

    step(28, "You", "Give a goal, a folder, the checks and the limits")
    step(244, "Engine", "Claude Code, Codex, your model or a command")
    step(460, "Your checks", "Run by code. The engine can't change them")
    p.box(676, 46, 176, 84, 10, p.c["up"], p.c["ink"])
    p.node(696, 70, "mark")
    p.text(710, 75, "Proven done", 16, weight=600)
    p.block(692, 97, "With the result of each check to read", 12.5, 148, step=1.4)
    for x in (204, 420, 636):
        p.path(f"M{x + 6} 88H{x + 33}", "soft")
        p.tip(x + 34, 88)
    p.text(656, 78, "pass", 12, "soft", anchor="middle")
    p.path("M520 130V188H332V138", "soft")
    p.tip(332, 136, "up")
    p.text(426, 180, "fail", 12, "soft", anchor="middle")
    p.text(426, 208, "The next time is stored: 5 min, 30 min, 2 h,", 12.5, "soft", anchor="middle")
    p.text(426, 225, "the next morning, then each day", 12.5, "soft", anchor="middle")
    p.path("M590 130V188H660", "soft")
    p.tip(662, 188)
    p.text(676, 186, "It needs you", 14, weight=600)
    p.text(676, 205, "It asks, reminds you, and", 12.5, "soft")
    p.text(676, 222, "goes on when you answer", 12.5, "soft")
    p.parts[1:] = ['<g transform="translate(0 -12)">', *p.parts[1:], "</g>"]
    p.h -= 24
    p.parts[0] = p.parts[0].replace('height="261"', 'height="237"')
    return p


def stored():
    """The measured numbers, from the stored results, so that the pictures cannot go stale."""
    results = HERE.parent.parent / "harness" / "bench" / "results"
    calm = [json.loads((results / f"day-{n}.json").read_text("utf-8"))["days"]["calm"]["work"]
            for n in ("today", "watched")]
    needless = [sum(w["needless"] for w in work.values()) for work in calm]
    rows = json.loads((results / "codemode.json").read_text("utf-8"))["rows"]
    tokens = {r["arm"]: r["input"] for r in rows if (r["task"], r["tools"]) == ("filter 400 rows", 59)}
    return (needless[0], needless[1], sum(w["runs"] for w in calm[1].values()),
            tokens["direct"], tokens["code"])


NEEDLESS_BEFORE, NEEDLESS, RUNS, DIRECT, CODE = stored()


CARDS = {
    "proof": ("Proof", "Done means that your checks passed",
              "An agent that says it is done only makes the checks run: a command, a file, a web address, a signed receipt or your own word. A check that breaks counts as failed.",
              "Tests and check scripts can be locked"),
    "always-on": ("Always on", "It wakes when there is work",
                  "Code watches files, addresses and commands without a model. When a provider is down it pauses, and it goes on by itself later. Each day can have a cap.",
                  f"Needless runs on a simulated day: {NEEDLESS_BEFORE} → {NEEDLESS}"),
    "schedules": ("Schedules", "The same command needs no model",
                  "A job runs a plain command at its times, proves it with the exit code and tells you when it fails. An agent can propose a schedule. Only you can start one.",
                  "A job uses 0 tokens"),
    "rewind": ("Rewind", "Long conversations make their own room",
               "Near the limit, old search results leave the conversation and the lines that were used stay. What was said, decided or changed is kept word for word.",
               "Right answers of 58: 44, a summary 31"),
    "skills": ("Skills", "A skill earns its record on your computer",
               "You approve the exact bytes, and one changed byte asks again. Tasks that passed or failed with a skill are counted, and one that keeps failing is suspended.",
               "Share them through a folder, signed"),
    "bots": ("Bots for a team", "The right account, or none",
             "Give a bot services over MCP and skills on one page. A sign-in is shared by the team, or each person uses their own from a pop-up. A write can wait for a yes.",
             "Paste what you were given, and it is read"),
    "code-mode": ("Code mode", "One small program, many calls",
                  "The model writes a short program that calls the bot's tools in a closed sandbox, so long results never enter the conversation. Off until an admin turns it on.",
                  f"Input tokens, estimated: {DIRECT:,} → {CODE:,}"),
    "desktop": ("Desktop app, a trial", "Work goes on with the window closed",
                "An Electron app for Windows that brings its own Python, finds Claude Code and Codex, and starts with a first task. It sits beside the clock, where you can stop everything.",
                "You build it yourself for now"),
}


def card(name, theme):
    label, title, body, fact = CARDS[name]
    p = Picture(430, 216, f"{label}. {title}. {body} {fact}.", theme)
    p.path("M30 34V184")
    p.node(30, 34, "open")
    p.text(48, 38.5, label, 13, "soft", 500)
    y = p.block(48, 68, title, 19, 356, "ink", 620, 1.25)
    end = p.block(48, y + 3, body, 14, 352)
    assert end < 180, (name, end)
    p.node(30, 184, "mark")
    assert width(fact, 14.5, 600) < 362, name
    p.text(48, 189, fact, 14.5, weight=600)
    return p


def evidence(theme):
    p = Picture(880, 196, "214 acceptance tests: 210 passed, 1 failed, 3 were not run.", theme)
    p.text(32, 62, "210 of 214", 38, weight=650)
    p.block(33, 92, "points of the specification have passed, each with its test named", 14.5, 250)
    for i in range(214):
        x, y = 324 + i % 54 * 9.7, 36 + i // 54 * 18
        if i < 210:
            p.box(x, y, 7.6, 7.6, 2, p.c["ink"])
        elif i == 210:
            p.box(x, y, 7.6, 7.6, 2, p.c["bad"])
        else:
            p.box(x + 0.75, y + 0.75, 6.1, 6.1, 2, "none", p.c["soft"])
    p.box(324, 127, 11, 11, 3, p.c["bad"])
    p.text(343, 137, f"1 failed: {NEEDLESS / RUNS:.1%} needless runs on a simulated day, the goal is 5%", 13.5, "soft")
    p.box(324.75, 151.75, 9.5, 9.5, 3, "none", p.c["soft"])
    p.text(343, 161, "3 not run: live tests with your own sign-in to Claude Code and Codex", 13.5, "soft")
    return p


def impact(theme):
    # The saved script: harness/bench/RESULTS-SAVED.md, round 4, a steady schedule, 2,954,967 and 184,198.
    facts = [
        (f"{NEEDLESS_BEFORE} → {NEEDLESS}", "needless wake-ups of a model on a simulated calm day"),
        (f"{2_954_967 / 184_198:.0f}× less", "tokens for a steady schedule that saved its script, in simulated jobs"),
        (f"{DIRECT:,} → {CODE:,}", "input tokens with code mode, estimated, for 400 rows and 59 tools"),
        ("0 tokens", "for a plain command on a schedule, as no model is asked"),
    ]
    p = Picture(880, 172, "What it saves: " + ". ".join(f"{a}: {b}" for a, b in facts) + ".", theme)
    for i, (number, words) in enumerate(facts):
        x = 32 + i * 212
        assert width(number, 28, 650) < 196, number
        p.node(x + 5, 30, "mark")
        p.text(x, 74, number, 28, weight=650)
        assert p.block(x, 100, words, 13.5, 184) < 172, words
    return p


def main():
    for theme in THEMES:
        drawn = {"hero": hero(theme), "loop": loop(theme), "evidence": evidence(theme), "impact": impact(theme)}
        drawn |= {f"card-{name}": card(name, theme) for name in CARDS}
        for name, picture in drawn.items():
            text = picture.svg()
            assert not re.search("[\u2014]", text)
            (HERE / f"{name}-{theme}.svg").write_text(text, encoding="utf-8", newline="\n")
    print(len(list(HERE.glob("*.svg"))), "pictures")


main()
