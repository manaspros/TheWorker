"""The lists for the three first tasks, and the checks of their answers.

Code does both, never a model.

    examples.py list  KIND FOLDER [SOURCE]    writes FOLDER/work/list.txt, and prints the same list
    examples.py check KIND FOLDER [SOURCE]    ends with 0 only if the answer holds; says why if not

The agent works in FOLDER/work and can change what is there. So what the check compares with, and
what it found, are kept beside that folder: before.json and proof.json. No listed file is opened.
"""

import json
import os
import sys
import time
from datetime import date
from pathlib import Path

MOST_ROWS = 1000
MOST_FILES = 300_000
LOADING = (".crdownload", ".part", ".partial", ".tmp", ".download")


class Wrong(Exception):
    """What does not hold, in words for the agent and for the person."""


def size(number):
    for unit, step in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if number >= step:
            return f"{number / step:.1f} {unit}"
    return f"{number} bytes"


def files(number):
    return "1 file" if number == 1 else f"{number} files"


def plain(name):
    """A name on one line. It is data, whatever it says."""
    return "".join(c if c.isprintable() else "?" for c in name)[:200]


# --- Downloads ------------------------------------------------------------------------------------


def measure(path):
    """Number, bytes and last date of the files in one entry. Links are not followed."""
    if path.is_symlink() or not path.is_dir():
        found = path.lstat()
        return 1, found.st_size, int(found.st_mtime)
    count = total = last = 0
    for folder, _, names in os.walk(path):
        for name in names:
            try:
                found = os.lstat(os.path.join(folder, name))
            except OSError:
                continue
            count, total, last = count + 1, total + found.st_size, max(last, int(found.st_mtime))
            if count > MOST_FILES:
                raise Wrong(f"There are too many files in {plain(path.name)}.")
    return count, total, last


def downloads(source):
    items = []
    for path in Path(source).iterdir():
        if path.name.lower() in ("desktop.ini", ".ds_store") or path.name.lower().endswith(LOADING):
            continue
        try:
            count, total, last = measure(path)
        except OSError:
            continue
        items.append(
            {"name": path.name, "folder": path.is_dir(), "files": count, "bytes": total, "at": last}
        )
    return sorted(items, key=lambda i: (-i["bytes"], i["name"]))


def downloads_text(items):
    lines = [
        f"{total(items)} in Downloads. "
        "The largest first: number, size, date of the last change, name."
    ]
    for number, i in enumerate(items[:MOST_ROWS], 1):
        inside = f" (a folder with {files(i['files'])})" if i["folder"] else ""
        lines.append(
            f"{number}. {size(i['bytes'])}, {date.fromtimestamp(i['at'])}, "
            f"{plain(i['name'])}{inside}"
        )
    if rest := items[MOST_ROWS:]:
        lines.append(f"And {total(rest)} in smaller entries.")
    return lines


def total(items):
    return f"{files(sum(i['files'] for i in items))}, {size(sum(i['bytes'] for i in items))}"


def check_downloads(before, now, answer):
    after = {i["name"]: i for i in now}
    gone = [i["name"] for i in before if after.get(i["name"]) != i]
    if gone:
        raise Wrong(
            f"{len(gone)} of the listed entries changed while the task ran. "
            f"The first is {plain(gone[0])}."
        )
    rows, taken = [], []
    for group in answer["groups"]:
        numbers = group["items"]
        if not numbers or not all(
            type(n) is int and 1 <= n <= min(len(before), MOST_ROWS) for n in numbers
        ):
            raise Wrong(f"The group {group['name']!r} names a number that is not in the list.")
        taken += numbers
        rows.append([text(group["name"]), total([before[n - 1] for n in numbers])])
    if len(taken) != len(set(taken)):
        raise Wrong("One entry is in two groups.")
    facts = [["Before", total(before)], ["After", total(now)]]
    if rows:
        facts.append(["The groups", total([before[n - 1] for n in taken])])
    said = (
        "The app listed the files before and after, by itself. "
        "It also added up the sizes in the answer."
    )
    if len(now) > len(before):
        said += " What is new came in while the task ran."
    return {"proof": "Nothing was changed", "rows": rows, "facts": facts, "how": said}


# --- What starts by itself ------------------------------------------------------------------------


def starts(source):
    if source:  # a folder that stands for this computer in a test
        return sorted(
            ({"name": p.stem, "from": "test"} for p in Path(source).iterdir()),
            key=lambda i: i["name"],
        )
    found = set()
    if sys.platform == "win32":
        import winreg

        run = r"Software\Microsoft\Windows\CurrentVersion\Run"
        for root, whose, view in (
            (winreg.HKEY_CURRENT_USER, "for you", 0),
            (winreg.HKEY_LOCAL_MACHINE, "for everyone", winreg.KEY_WOW64_64KEY),
            (winreg.HKEY_LOCAL_MACHINE, "for everyone", winreg.KEY_WOW64_32KEY),
        ):
            try:
                with winreg.OpenKey(root, run, 0, winreg.KEY_READ | view) as key:
                    # Only the name. The command beside it can hold a key.
                    found |= {
                        (winreg.EnumValue(key, n)[0], whose)
                        for n in range(winreg.QueryInfoKey(key)[1])
                    }
            except OSError:
                continue
        menu = r"Microsoft\Windows\Start Menu\Programs\Startup"
        places = [
            (Path(os.environ.get("APPDATA", "")) / menu, "for you"),
            (Path(os.environ.get("PROGRAMDATA", "")) / menu, "for everyone"),
        ]
    elif sys.platform == "darwin":
        places = [
            (Path.home() / "Library/LaunchAgents", "for you"),
            (Path("/Library/LaunchAgents"), "for everyone"),
        ]
    else:
        places = [
            (Path.home() / ".config/autostart", "for you"),
            (Path("/etc/xdg/autostart"), "for everyone"),
        ]
    for place, whose in places:
        if place.is_absolute() and place.is_dir():
            found |= {(p.stem, whose) for p in place.iterdir() if p.name != "desktop.ini"}
    return [{"name": name or "(no name)", "from": whose} for name, whose in sorted(found)]


def apps(number):
    return "1 app starts" if number == 1 else f"{number} apps start"


def starts_text(items):
    return [f"{apps(len(items))} by themselves: number, name, for whom."] + [
        f"{n}. {plain(i['name'])}, {i['from']}" for n, i in enumerate(items, 1)
    ]


def check_starts(before, now, answer):
    if before != now:
        raise Wrong("What starts by itself changed while the task ran.")
    said = {a["item"]: a for a in answer["apps"]}
    if sorted(said) != list(range(1, len(before) + 1)) or len(answer["apps"]) != len(before):
        raise Wrong(f"The answer has to explain each of the {len(before)} numbers exactly once.")
    order = sorted(said.values(), key=lambda a: (a["needed"] is not False, a["item"]))
    rows = [
        [
            f"{plain(before[a['item'] - 1]['name'])}"
            f"{'' if a['needed'] else ': you could do without'}",
            text(a["what"]),
        ]
        for a in order
    ]
    facts = [
        ["Before", apps(len(before))],
        ["After", apps(len(now))],
        ["Explained", f"{len(said)} of {len(before)}"],
    ]
    return {
        "proof": "Nothing was changed",
        "rows": rows,
        "facts": facts,
        "how": "The app made the list before and after, by itself, and compared the two.",
    }


# --- Dinners --------------------------------------------------------------------------------------


def check_dinners(_before, _now, answer):
    dinners, bought = answer["dinners"], {text(b).lower() for b in answer["to_buy"]}
    if len(dinners) != 3:
        raise Wrong("There have to be three dinners.")
    needs = {text(n).lower() for d in dinners for n in d["needs"]}
    if missing := sorted(needs - bought):
        raise Wrong(f"Not on the shopping list, word for word: {', '.join(missing)}.")
    longest = max(d["minutes"] for d in dinners)
    if longest > 30:
        raise Wrong(f"One dinner takes {longest} minutes, and 30 is the most.")
    rows = [[text(d["name"]), f"{d['minutes']} minutes"] for d in dinners]
    facts = [
        ["In the dinners", f"{len(needs)} things"],
        ["On the list", f"{len(needs)} of {len(needs)}"],
        ["Longest dinner", f"{longest} minutes, as the answer says"],
    ]
    return {
        "proof": "The list has everything",
        "rows": rows,
        "facts": facts,
        "after": "To buy: " + ", ".join(text(b) for b in answer["to_buy"]) + ".",
        "how": "The app compared the list with the three dinners, one thing at a time.",
    }


# --------------------------------------------------------------------------------------------------


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise Wrong("A text in the answer is missing.")
    return value.strip()[:500]


KINDS = {
    "downloads": (downloads, downloads_text, check_downloads),
    "starts": (starts, starts_text, check_starts),
    "dinners": (lambda _source: [], lambda _items: [], check_dinners),
}


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def main(what, kind, folder, source=""):
    make, words, holds = KINDS[kind]
    folder, work = Path(folder), Path(folder) / "work"
    if what == "list":
        work.mkdir(parents=True, exist_ok=True)
        # An answer or a proof of an earlier time must not pass for one of this time.
        for old in (work / "answer.json", folder / "proof.json"):
            old.unlink(missing_ok=True)
        items = make(source)
        write(folder / "before.json", items)
        shown = "\n".join(words(items))
        if shown:
            (work / "list.txt").write_text(shown + "\n", encoding="utf-8")
        print(shown)
        return 0
    before = json.loads((folder / "before.json").read_text("utf-8"))
    try:
        try:
            answer = json.loads((work / "answer.json").read_text("utf-8-sig"))
            proof = holds(before, make(source), answer)
            proof |= {
                "ok": True,
                "intro": text(answer["intro"]),
                "outro": str(answer.get("outro") or "")[:1000],
            }
        except FileNotFoundError:
            raise Wrong("There is no file answer.json.") from None
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise Wrong(
                "answer.json does not have the form that was asked for "
                f"({type(error).__name__}: {error})."
            ) from None
    except Wrong as problem:
        write(folder / "proof.json", {"ok": False, "why": str(problem), "at": time.time()})
        print(problem)
        return 1
    write(folder / "proof.json", proof | {"at": time.time()})
    print(proof["proof"])
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
