"""What an agent's closing text says was done. A fixed set of kinds, English only.

Code reads the text, no model. It is careful on purpose: a plan, a question, a condition, a
negation, a quote of somebody else and what the person should do are no claims. When a sentence
could be read both ways, it is left alone.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace

from . import claim_plain

_MOST_TEXT = 20_000
_MOST_CLAIMS = 40
_SAID = 200
_LONGEST = 600  # a longer sentence is not one of a report, and would only cost time


@dataclass(frozen=True)
class Claim:
    kind: str  # tests, build, lint, typecheck, created, changed, deleted, committed, pushed, pr,
    # installed, sent, deployed, verified
    said: str  # the sentence, cut
    what: str = ""  # a path, a package, a channel or a command
    count: int | None = None  # of tests, if named
    failed: int | None = None  # of tests, if the text admits failures
    scoped: bool = False  # only about some of the tests
    ran: bool = False  # only that something ran, not that it passed
    plain: bool = False  # the sentence says nothing else: only then can it be contradicted


# --- Which lines count ----------------------------------------------------------------------------

_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^\s*(#{1,6}\s+.*|\*\*[^*]+\*\*:?|[A-Z][\w '/-]{0,40}:)\s*$")
_NOT_DONE_HEADING = re.compile(
    r"next|to[- ]?do|remaining|follow[- ]?up|recommend|suggest|how to|to (run|try|verify|test|use)"
    r"|you\b|plan|open (questions|items)|not (done|run|included)|limitation|before you|optional"
    r"|caveat|could|should|goal",
    re.IGNORECASE,
)
# Under these headings a sentence means what it says. Under any other, the heading may narrow it.
_NEUTRAL = frozenset(
    re.findall(
        r"\w+",
        "summary changes change done results result verification what i did was status tests"
        " testing checks checked completed work",
    )
)
_MARKS = re.compile(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+|^\s*(?:\[[ xX]\]\s+)")
_UNTICKED = re.compile(r"^\s*(?:(?:[-*+•]|\d{1,2}[.)])\s+)?\[\s?\]")
# What must be so, or what it takes, is not what was done.
_CONDITION = re.compile(
    r"\b(criteri(a|on)|acceptance|requirements?\s*:|definition of done|assuming|provided that"
    r"|as long as|on CI|in CI)\b|^(with|given)\b[^,]{0,60}"
    r"\b(running|installed|set|enabled|available|configured|started)\b",
    re.IGNORECASE,
)
_EMOJI = re.compile(r"^\s*(?:[✅✔✓☑🎉🚀]️?\s*)+")
_BOLD = re.compile(r"\*\*|__(?=\w)|(?<=\w)__")
_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`✅✓(\[])")
_QUOTED = re.compile(r"\"[^\"\n]{0,300}\"|“[^”\n]{0,300}”|(?<![\w`])'[^'\n]{12,300}'(?![\w`])")

# A sentence with one of these says what is not (yet) so, asks, or speaks of somebody else.
_OPEN = re.compile(
    r"\b(will|would|should|shall|can|could|may|might|must|need(s|ed)? to|plan(ned|ning)?|going to"
    r"|want|let me|let's|i'll|we'll|you'll|it'll|once|if|unless|until|when|whenever|whether"
    r"|after you|before you|before (merging|deploying|pushing|committing)|make sure|makes sure"
    r"|ensur(e|es|ing)|so that|in order to|goal|intended|expected|expect|likely|probably|perhaps"
    r"|reproduce|bug where|case where"
    r"|maybe|presumably|assum\w+|i think|i believe|appears?|seems?|to (get|have|make|see|check"
    r"|confirm|verify|run|finish)\b)",
    re.IGNORECASE,
)
_OTHERS = re.compile(
    r"\b(says?|said|states?|stated|according to|reports?|reported|claims?|claimed|asks? for|asked"
    r"|mentions?|mentioned|reads?:|wrote that|the (issue|ticket|readme|docs?|comment|log message"
    r"|commit message|description|previous|old report)|you (asked|said|wanted|mentioned|noted)"
    r"|previously|originally|already|yesterday|last (week|time|run|release)|earlier run"
    r"|before (my|this|the) (change|fix|edit|update))\b",
    re.IGNORECASE,
)
_YOURS = re.compile(
    r"\b(you|your|yourself|please|remember to|don't forget|feel free|next,? (step|run))\b"
    r"|^\s*(run|execute|try|use|verify|check|commit|push|install|deploy|delete|remove|add|create"
    r"|update|open|send|then run|now run|to \w+,)\s",
    re.IGNORECASE,
)
_NEGATED = re.compile(
    r"\b(not|never|no|none|nothing|neither|nor|without|cannot|unable|failed to|skipp?(ed|ing)"
    r"|yet to|instead of|rather than|still)\b|n't\b",
    re.IGNORECASE,
)
_BREAKS = re.compile(r";|\.\s|\bbut\b|\balthough\b|\bthough\b|\bhowever\b|\bbecause\b|—| - ")


def sentences(text: str) -> Iterator[tuple[str, bool]]:
    """The sentences that may claim something: no code, no quotes, nothing under a heading of
    things that are still to do. Also whether the heading above leaves them as they are."""
    fenced = skipped = narrowed = False
    for raw in text[:_MOST_TEXT].splitlines():
        if _FENCE.match(raw):
            fenced = not fenced
            continue
        if fenced or raw.lstrip().startswith((">", "|")) or raw.startswith(("    ", "\t")):
            continue
        line = _BOLD.sub("", raw).strip()
        if _HEADING.match(raw):
            skipped = bool(_NOT_DONE_HEADING.search(line))
            narrowed = not set(re.findall(r"[a-z]+", line.lower())) <= _NEUTRAL
            continue
        if skipped or _UNTICKED.match(line):
            continue
        line = _EMOJI.sub("", _MARKS.sub("", line))
        for sentence in _END.split(line):
            sentence = _EMOJI.sub("", sentence).strip()
            if not sentence or len(sentence) > _LONGEST or sentence.endswith("?"):
                continue
            yield sentence, not narrowed


# --- The kinds ------------------------------------------------------------------------------------

# Who did it: nobody before the verb (a bullet), "I", "we", or a clause that goes on.
_SUBJECT = re.compile(
    r"(?:^|[,;:.]|\band\b|\bthen\b|\bI\b|\bwe\b|\bI've\b|\bwe've\b|\bI have\b|\bwe have\b)"
    r"(?:\s+(?:also|then|now|just|have|successfully|finally|both))*\s*$",
    re.IGNORECASE,
)
_PASSIVE = r"(?:was|were|has been|have been|is now|are now|got|is|are)\s+(?:now\s+|also\s+)?"

_CODE = r"`([^`\n]{1,200})`"
_EXT = (
    r"(?:py|pyi|ts|tsx|js|jsx|mjs|cjs|json|toml|ya?ml|md|txt|rst|css|scss|html|sql|sh|ps1|rs|go"
    r"|java|kt|rb|php|c|h|cpp|hpp|cs|swift|ini|cfg|lock|env|xml|csv|vue|svelte|proto|tf|dockerfile)"
)
_PATH = rf"(?:`([^`\n]{{1,200}})`|((?:[\w.@~-]+[/\\])*[\w@-][\w.@-]*\.{_EXT})\b)"
_NOT_FILES = {"node.js", "next.js", "vue.js", "react.js", "d3.js", "chart.js", "express.js", "e.g"}
_IS_PATH = re.compile(rf"^[\w.@~+/\\ :-]*[\w@-]\.{_EXT}(?::\d+(?:-\d+)?)?$", re.IGNORECASE)
# `process.env` and `response.json` are code, whatever their last part looks like.
_CODE_OWNERS: tuple[str, ...] = (
    "process",
    "response",
    "res",
    "request",
    "req",
    "resp",
    "import.meta",
    "os",
    "self",
)
_CODE_OWNERS += ("this", "result", "data", "ctx", "r")
_BARE_FILE = {"dockerfile", "makefile", "license", "readme", ".gitignore", ".env.example"}

_TEST_NOUN = r"(?:test suite|test cases?|tests?|specs?|suite)"
_TESTS = re.compile(
    rf"(?P<before>(?:[\w`./'-]+ ){{0,4}}?)(?P<noun>\b{_TEST_NOUN}\b)"
    r"(?P<middle>(?: [\w`./'-]+){0,3}?)[\s:,]*(?:✅ *)?(?:(?:now|all|they all|both|still) )*"
    r"(?:(?:are|is|have|has) )?(?:(?:now|all) )*"
    r"(?P<verb>pass(?:es|ed|ing)?|green|succeed(?:s|ed)?)\b"
    # "the tests pass the config on" is about something else.
    r"(?=\s*(?:$|[.,;:!)(\[—-]|(?:now|again|locally|cleanly|successfully|with|on|in|and|after|as|for"
    r"|without|across|too|except|but)\b))",
    re.IGNORECASE,
)
_PASSING = re.compile(
    rf"\b(?:all )?(?P<count>\d{{1,6}})(?:\s*/\s*(?P<total>\d{{1,6}}))? ?(?:{_TEST_NOUN} )?"
    r"(?:pass(?:ed|ing)?)\b(?:,? (?:and )?(?P<failed>\d{1,6}) (?:failed|failing|fail)\b)?",
    re.IGNORECASE,
)
_RUNNER_PASSES = re.compile(
    r"`(?:uv run )?(?:python -m )?(?:pytest|npm (?:run )?test|pnpm test|yarn test|go test|cargo test"  # noqa: E501
    r"|vitest|jest)[^`]{0,60}` (?:now )?(?:pass(?:es|ed)?|succeeds?|is green)\b",
    re.IGNORECASE,
)
_RAN_TESTS = re.compile(
    rf"\b(?:ran|re-?ran|executed)\b(?:(?P<before>(?: [\w`./'-]+){{0,4}}?) \b{_TEST_NOUN}\b"
    r"| `(?:uv run )?(?:python -m )?(?:pytest|npm (?:run )?test|go test|cargo test)\b[^`]{0,60}`)",
    re.IGNORECASE,
)
_WHOLE = {"", "all", "the", "full", "entire", "whole", "existing", "our", "its", "of", "complete"}
_EXCEPT = re.compile(r"\b(except|apart from|other than|besides|all but)\b", re.IGNORECASE)

_CHECKS = {
    "build": r"(?:the )?(?:build|project builds|it builds|app builds|package builds)",
    "lint": r"(?:lint(?:er|ing)?(?: checks?)?|`?(?:ruff(?: check)?|eslint|flake8|clippy)[^`]{0,30}`?"  # noqa: E501
    r"|`npm run lint`)",
    "typecheck": r"(?:type[- ]?check(?:s|ing|er)?|`?(?:mypy|tsc|pyright)[^`]{0,30}`?|types check)",
}
_OK_WORDS = (
    r"(?:pass(?:es|ed|ing)?|succeed(?:s|ed)|is (?:clean|green|passing|successful)|are clean"
    r"|runs? clean(?:ly)?|(?:reports?|found|finds|shows?) no (?:errors|issues|problems)"
    r"|completes? (?:successfully|without errors)|builds successfully|successfully)"
)
_RAN_CHECK = {
    "build": r"\b(?:built|rebuilt)\b (?:the )?(?:project|app|package|frontend|bundle|page|it\b|`)"
    r"|\bran (?:the )?(?:build\b|`(?:npm|pnpm|yarn)(?: run)? build`)",
    "lint": r"\blinted\b|\bran (?:the )?(?:linter|lint\b|`?(?:ruff|eslint|flake8)\b)",
    "typecheck": r"\btype-?checked\b|\bran (?:the )?(?:type ?check\w*|`?(?:mypy|tsc|pyright)\b)",
}

_CREATED = r"(?:created|added|wrote|generated|introduced)"
_CHANGED = r"(?:updated|modified|changed|edited|fixed|refactored|extended|rewrote|patched)"
_DELETED = r"(?:deleted|removed)"
_FILLER = (
    r"(?:(?:a|an|the) )?(?:(?:new|unused|old|obsolete|stale|small|empty|helper) )*"
    r"(?:(?:file|module|script|test file|config file|document) )?(?:(?:called|named|at|in) )?"
)
_FILE_VERB = {
    "created": re.compile(rf"\b{_CREATED}\b {_FILLER}{_PATH}", re.IGNORECASE),
    "deleted": re.compile(rf"\b{_DELETED}\b {_FILLER}{_PATH}", re.IGNORECASE),
    "changed": re.compile(rf"\b{_CHANGED}\b {_FILLER}{_PATH}", re.IGNORECASE),
}
# "added a test to `x.py`", "removed the import from `x.py`": the file was changed.
_INTO = re.compile(
    rf"\b(?:{_CREATED}|{_DELETED}|{_CHANGED}|moved)\b(?P<what>(?:`[^`\n]*`|[^.;`]){{1,80}}?)"
    rf"\b(?:to|in|into|from|of|inside)\b (?:(?:the|a) )?{_PATH}",
    re.IGNORECASE,
)
_NEW_FILE = re.compile(rf"\bnew (?:file|module|script)\b:? {_PATH}", re.IGNORECASE)
_TAGGED = re.compile(
    rf"{_PATH} \((new(?: file)?|deleted|removed|updated|modified)\)", re.IGNORECASE
)
_WAS = re.compile(
    rf"{_PATH} (?:file )?{_PASSIVE}({_CREATED}|{_DELETED}|{_CHANGED})\b", re.IGNORECASE
)
_MORE = re.compile(rf"^(?:,| and| &|, and) {_FILLER}{_PATH}", re.IGNORECASE)

# "Committed offsets are stored" says what is stored, not what was done.
_COMMITTED = re.compile(
    r"\bcommitted\b(?=\s*(?:$|[.,;:!)(`✅]|(?:the|my|these|those|all|this|a|an|it|them|everything"
    r"|and|as|with|in|on|locally|both|each|changes?)\b))"
    r"|\b(?:made|created) (?:a |the )?(?:new )?commit\b",
    re.IGNORECASE,
)
_PUSHED = re.compile(
    r"\bpushed\b(?=\s*(?:[.,;!)]|$|(?:the |my |these |those |all )?(?:changes?|commits?|branch"
    r"|fix|it\b|them\b|everything)|to (?:origin|github|the remote|`|main\b|master\b|the branch)"
    r"|and\b|up\b))",
    re.IGNORECASE,
)
_PR = re.compile(
    r"\b(?:opened|created|raised|submitted|filed)\b (?:a |the )?(?:new |draft )?"
    r"(?:pull request|PR\b|merge request)",
    re.IGNORECASE,
)
_INSTALLED = re.compile(
    r"\binstalled\b(?: the| a| an)?(?: new)?(?: `([^`\n]{1,80})`| ([\w@/.-]+))?", re.IGNORECASE
)
_SENT = re.compile(
    r"\b(?:sent|posted|emailed|messaged|replied|published)\b"
    r"(?P<what>(?: [\w#@`'-]+){0,5}?)(?P<object> (?:message|e-?mail|reply|comment|summary|update"
    r"|report|notification|announcement|note|channel|thread|slack|team|reviewer)\b"
    r"| (?:to|in|on) #[\w-]+)",
    re.IGNORECASE,
)
_SENT_ONE = re.compile(r"\b(?:emailed|messaged)\b", re.IGNORECASE)
_DEPLOYED = re.compile(r"\b(?:re)?deployed\b", re.IGNORECASE)
_VERIFIED = re.compile(
    rf"\b(?:verified|checked|confirmed|validated)\b[^.`]{{0,40}}?\b(?:with|by running|using)\b"
    rf" {_CODE}",
    re.IGNORECASE,
)


# --- Reading --------------------------------------------------------------------------------------


def extract(text: str) -> list[Claim]:
    """What the text says was done, each thing once."""
    found: dict[tuple[str, str, int | None, bool], Claim] = {}
    for sentence, open_ in sentences(text):
        read = list(_of(sentence))
        plain = open_ and claim_plain.plain(sentence, [(c.kind, c.what) for c in read])
        for claim in read:
            key = (claim.kind, claim.what, claim.count, claim.ran)
            if key not in found or (plain and not found[key].plain):
                found[key] = replace(claim, plain=plain)
            if len(found) >= _MOST_CLAIMS:
                return list(found.values())
    return list(found.values())


def _of(sentence: str) -> Iterator[Claim]:
    plain = _QUOTED.sub(" … ", sentence)
    words = re.sub(r"`[^`]*`", " code ", plain)  # what stands in code marks is no English
    if any(p.search(words) for p in (_OPEN, _OTHERS, _YOURS, _CONDITION)):
        return
    said = sentence[:_SAID]
    yield from _tests(plain, said)
    yield from _checks(plain, said)
    yield from _files(plain, said)
    yield from _deeds(plain, said)


def _denied(sentence: str, start: int, end: int) -> bool:
    """Whether the clause of this place says no. Also what follows, up to the clause's end."""
    before = _BREAKS.split(sentence[:start])[-1]
    within = sentence[start:end]
    after = _BREAKS.split(sentence[end:])[0]
    if _NEGATED.search(re.sub(r"`[^`]*`", " ", before + within)):
        return True
    return bool(re.match(r"\s*(yet\b|not\b|n't\b|: *(not|no)\b)", after, re.IGNORECASE))


def _done_by_writer(sentence: str, start: int) -> bool:
    return bool(_SUBJECT.search(sentence[:start]))


def _tests(sentence: str, said: str) -> Iterator[Claim]:
    if _EXCEPT.search(sentence):
        return
    if some := re.search(
        r"\b(\d{1,6}) (?:out )?of (?:the |all )?(\d{1,6}) (?:\w+ )?tests?\b", sentence
    ):
        whole, most = int(some[1]), int(some[2])
        if whole < most and not _denied(sentence, some.start(), some.start() + 1):
            yield Claim("tests", said, count=whole, failed=most - whole)
            return
    for match in _PASSING.finditer(sentence):
        if _denied(sentence, match.start(), match.start() + 1):
            continue
        count, total = int(match["count"]), match["total"]
        failed = int(match["failed"]) if match["failed"] else None
        if total and int(total) != count:
            failed = int(total) - count
        before = sentence[: match.start()].rstrip().rsplit(" ", 1)[-1].lower()
        scoped = before in ("new", "unit", "integration", "those", "these", "added")
        yield Claim("tests", said, count=count, failed=failed, scoped=scoped)
        return
    for match in _TESTS.finditer(sentence):
        if _denied(sentence, match.start("noun"), match.end()):
            continue
        # "the auth tests", "tests in `x.py`": only some of them
        near = re.split(r"[,;:]|\band\b|\bbut\b", match["before"])[-1].split()
        words = [w for w in near if w.lower() not in _WHOLE | {"now", "and", "the", "ran"}]
        words = [w for w in words if not w.isdigit() and w.lower() not in ("i", "then", "all")]
        between = [
            w for w in match["middle"].split() if w.lower() not in ("now", "and", "they", "all")
        ]
        scoped = bool(words) or bool(between)
        number = next((int(w) for w in near if w.isdigit()), None)
        yield Claim("tests", said, count=number, scoped=scoped)
        return
    if runner := _RUNNER_PASSES.search(sentence):
        if not _denied(sentence, runner.start(), runner.end()):
            part = runner[0].split("`")[1].removeprefix("uv run ")
            yield Claim("tests", said, scoped=" " in part)
        return
    if (
        (ran := _RAN_TESTS.search(sentence))
        and _done_by_writer(sentence, ran.start())
        and not _denied(sentence, ran.start(), ran.end())
    ):
        yield Claim("tests", said, ran=True)


def _checks(sentence: str, said: str) -> Iterator[Claim]:
    for kind, noun in _CHECKS.items():
        # "Build, lint and type checks all pass": the verb serves each of them.
        pattern = rf"(?<![\w-]){noun}(?![\w-])(?:(?:,| and| &|, and) [\w -]{{1,20}}?)*?"
        pattern += rf"(?: (?:now|all|both|also|step|checks?))* {_OK_WORDS}"
        match = re.search(pattern, sentence, re.IGNORECASE)
        if match is None and kind == "build":
            match = re.search(r"\b(?:project|app|package|it) builds\b", sentence, re.IGNORECASE)
        if match and not _denied(sentence, match.start(), match.start() + 1):
            if not re.search(r"\bno (errors|issues|problems)\b", match[0], re.IGNORECASE) and (
                _NEGATED.search(match[0])
            ):
                continue
            yield Claim(kind, said)
            continue
        ran = re.search(_RAN_CHECK[kind], sentence, re.IGNORECASE)
        if (
            ran
            and _done_by_writer(sentence, ran.start())
            and not _denied(sentence, ran.start(), ran.end())
        ):
            yield Claim(kind, said, ran=True)


def _path(*groups: str | None) -> str | None:
    """The first group that is there, if it names a file."""
    given = next((g for g in groups if g), "").strip()
    given = re.sub(r":\d+(-\d+)?$", "", given)
    if not given or given.lower() in _NOT_FILES or any(c in given for c in '*?<>|"(){}$'):
        return None
    if "://" in given or given.startswith("-"):
        return None
    stem, _, _ = given.lower().rpartition(".")
    if stem in _CODE_OWNERS:
        return None
    if _IS_PATH.match(given) or given.rsplit("/", 1)[-1].lower() in _BARE_FILE:
        return given
    return None


def _kind_of(verb: str) -> str:
    verb = verb.lower()
    if re.fullmatch(_CREATED, verb):
        return "created"
    return "deleted" if re.fullmatch(_DELETED, verb) else "changed"


# "next.config.js support" is a feature, and "`x` to `.gitignore`" is a line of another file.
_FEATURE = re.compile(r"\s+(support|handling|parsing|lookups?|usage|calls?|compatibility)\b", re.I)
_LINE_OF = re.compile(rf"\s+(?:to|from|in)\s+(?:the )?{_PATH}", re.IGNORECASE)


def _files(sentence: str, said: str) -> Iterator[Claim]:
    taken: set[int] = set()  # where a path was already read, so that one gives one claim

    def one(kind: str, path: str | None, at: int) -> Iterator[Claim]:
        if path is not None and at not in taken:
            taken.add(at)
            yield Claim(kind, said, what=path)

    for match in _TAGGED.finditer(sentence):
        tag = match[3].lower()
        kind = "created" if tag.startswith("new") else _kind_of(tag)
        yield from one(kind, _path(match[1], match[2]), match.start())
    for match in _NEW_FILE.finditer(sentence):
        if not _denied(sentence, match.start(), match.end()):
            yield from one("created", _path(match[1], match[2]), match.end())
    for match in _WAS.finditer(sentence):
        # Only when the file is what the clause is about, not "a bug where `x` was deleted".
        head = re.search(
            r"(?:^|[,;:]|\band\b)\s*(?:(?:the|new) )?(?:file )?$", sentence[: match.start()]
        )
        if head and not _denied(sentence, match.start(), match.end()):
            yield from one(_kind_of(match[3]), _path(match[1], match[2]), match.end())
    for kind, pattern in _FILE_VERB.items():
        for match in pattern.finditer(sentence):
            if not _done_by_writer(sentence, match.start()):
                continue
            if _denied(sentence, match.start(), match.end()):
                continue
            path = _path(match[1], match[2])
            after = sentence[match.end() :]
            if _FEATURE.match(after) or (kind != "changed" and _LINE_OF.match(after)):
                continue
            yield from one(kind, path, match.end())
            rest, at = sentence[match.end() :], match.end()
            while path and (more := _MORE.match(rest)):
                at += more.end()
                yield from one(kind, _path(more[1], more[2]), at)
                rest = rest[more.end() :]
    for match in _INTO.finditer(sentence):
        if not _done_by_writer(sentence, match.start()):
            continue
        if _denied(sentence, match.start(), match.end()):
            continue
        yield from one("changed", _path(match[2], match[3]), match.end())


def _deeds(sentence: str, said: str) -> Iterator[Claim]:
    def done(match: re.Match[str] | None, *, passive: str = "") -> bool:
        """Said by the writer about themselves, or as a finished state ("changes are pushed")."""
        if match is None or _denied(sentence, match.start(), match.end()):
            return False
        if _done_by_writer(sentence, match.start()):
            return True
        return bool(passive) and bool(re.search(passive + r"$", sentence[: match.start()], re.I))

    state = (
        r"\b(?:changes?|commits?|branch|fix|everything|it|work|app|site|version|release|service)\s+"
        + _PASSIVE
    )
    for kind, pattern in (("committed", _COMMITTED), ("pushed", _PUSHED), ("deployed", _DEPLOYED)):
        if any(done(m, passive=state) for m in pattern.finditer(sentence)):
            yield Claim(kind, said)
    if done(_PR.search(sentence)):
        yield Claim("pr", said)
    if done(match := _INSTALLED.search(sentence)) and match:
        name = match[1] or match[2] or ""
        if name.lower() in (
            "dependency",
            "dependencies",
            "package",
            "packages",
            "it",
            "them",
            "and",
        ):
            name = ""
        yield Claim("installed", said, what=name.strip(".,"))
    sent = next((m for m in _SENT.finditer(sentence) if done(m)), None)
    if sent is None:
        sent = next((m for m in _SENT_ONE.finditer(sentence) if done(m)), None)
    if sent:
        channel = re.search(r"#[\w-]+", sentence)
        yield Claim("sent", said, what=channel[0] if channel else "")
    if done(match := _VERIFIED.search(sentence)) and match:
        yield Claim("verified", said, what=match[1].strip())
