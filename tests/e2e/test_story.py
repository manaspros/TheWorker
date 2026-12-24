"""J01: the whole story in a phone-sized browser, against the real services and nothing faked.

Asha reads Hindi, Ravi reads English, the officer decides on the desk screen and the lab moves the
clock, kills a worker, loses a reply, changes a rule and sends bad skills. The test asserts on test
ids and `data-*` attributes (web/TESTIDS.md), so wording can change without breaking it.
"""

from __future__ import annotations

import os
import re
import secrets
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from playwright.sync_api import (
    Browser,
    Locator,
    Page,
    ViewportSize,
    expect,
    sync_playwright,
)

from theworker.contracts import DocKind
from theworker.demo.people import PEOPLE
from theworker.stack import ROOT, Stack, web_is_built
from theworker.verify.world import TAG, clear_away

SCREENS = ROOT / "docs" / "evidence" / "screens"
PHONE = ViewportSize(width=390, height=844)
NEWEST = {DocKind.INCOME_CERTIFICATE: "income_certificate_2026.pdf"}
STEP = 45_000  # a page may be compiled on its first visit, and a worker may be restarting


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    assert web_is_built(), "the web app is not there, so the story cannot be shown"
    name = f"{os.environ.get(TAG, 'e2e')}w{secrets.token_hex(2)}"
    running = Stack(prefix=name, web=True, keep=True)
    try:
        with running:
            yield running
    finally:
        clear_away(running)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        chrome = p.chromium.launch()
        yield chrome
        chrome.close()


@dataclass
class Phone:
    """One person's browser. It keeps their language and takes the pictures."""

    page: Page
    url: str
    lang: str
    shots: list[Path]
    stack: Stack
    errors: list[str] = field(default_factory=list)

    def go(self, path: str) -> None:
        self.page.goto(self.url + path)
        expect(self.page.get_by_test_id("simulated-label").first).to_be_visible(timeout=STEP)

    def at(self, testid: str, extra: str = "") -> Locator:
        return self.page.locator(f'[data-testid="{testid}"]{extra}')

    def click(self, testid: str, extra: str = "") -> None:
        self.at(testid, extra).first.click(timeout=STEP)

    def shot(self, name: str) -> None:
        """Also the place where every screen is held to the same rules."""
        page = self.page
        assert page.evaluate("document.documentElement.lang") == self.lang, name
        wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert wide <= 0, f"{name} scrolls sideways by {wide}px at 390px"
        expect(page.get_by_test_id("simulated-label").first).to_be_visible()
        expect(page.get_by_test_id("sample-data")).to_have_count(0)
        words = page.locator("main, body").first.inner_text()
        hindi = len(re.findall(r"[\u0900-\u097f]", words))
        assert (hindi > 40) if self.lang == "hi" else True, f"{name} is not in Hindi"
        path = SCREENS / f"{len(self.shots) + 1:02}-{name}.png"
        page.screenshot(path=path, full_page=True)
        self.shots.append(path)
        print(path)


def open_phone(browser: Browser, stack: Stack, lang: str, shots: list[Path]) -> Phone:
    context = browser.new_context(viewport=PHONE, device_scale_factor=2, locale=f"{lang}-IN")
    context.set_default_timeout(STEP)
    phone = Phone(context.new_page(), stack.url("web"), lang, shots, stack)
    phone.page.on("pageerror", lambda e: phone.errors.append(str(e)))
    phone.go("/")
    if phone.page.evaluate("document.documentElement.lang") != lang:
        phone.click("lang-switch")
        expect(phone.page.locator(f'html[lang="{lang}"]')).to_have_count(1, timeout=STEP)
    return phone


# --- what a person does -------------------------------------------------------------------


def state(phone: Phone, *wanted: str) -> str:
    """Wait on the case page until the case is in one of these states."""
    css = ", ".join(f'[data-testid="case-state"][data-state="{s}"]' for s in wanted)
    found = phone.page.locator(css).first
    expect(found).to_be_visible(timeout=STEP)
    return found.get_attribute("data-state") or ""


def tell(phone: Phone, who: str, text: str) -> str:
    """Type a request on the home screen. Returns the path of its case."""
    phone.go(f"/{who}")
    phone.at("tell-text").fill(text)
    phone.click("tell-submit")
    expect(phone.at("heard")).to_contain_text(text, timeout=STEP)
    href = phone.at("heard-open-case").get_attribute("href")
    assert href
    return href


def case_of(phone: Phone, who: str, path: str) -> dict[str, Any]:
    agent = phone.stack.config["agents"][who]
    reply = httpx.get(
        f"{agent['url']}/cases/{path.rpartition('/')[2]}",
        headers={"Authorization": f"Bearer {agent['owner_token']}"},
    )
    found: dict[str, Any] = reply.raise_for_status().json()
    return found


def open_questions(phone: Phone, who: str) -> tuple[str, list[dict[str, str]]]:
    """Which questions the screen shows, in its order. The page does not name their fields."""
    case = case_of(phone, who, phone.page.url)
    return case["state"], case["questions"]


def answer_all(phone: Phone, who: str) -> list[str]:
    """Answer on the screen whatever the agent asks, as this person truthfully would.

    Asked whether the dates on file are true, both say no: their service letters show others.
    """
    person, given = PEOPLE[who], list[str]()
    typed = {"exam_code": "SIM-CLERK-A", "candidate_name": person.name}
    typed |= {"marksheet_name": person.name}
    for _ in range(12):
        if state(phone, "NEEDS_INPUT", "AWAITING_APPROVAL", "FIXING") == "AWAITING_APPROVAL":
            return given
        now, questions = open_questions(phone, who)
        if now != "NEEDS_INPUT" or not questions:
            phone.page.wait_for_timeout(300)
            continue
        question = questions[0]
        form = phone.at("question").first
        name = question.get("field", "")
        if question["code"] == "NEED_PAPER" or name == "service_periods":
            kind = DocKind(question.get("doc", "SERVICE_LETTER"))
            wanted = NEWEST.get(kind)
            paper = next(
                p for p in person.papers if p.kind is kind and wanted in (None, p.filename)
            )
            form.get_by_test_id("paper-file").set_input_files(person.path(paper))
            form.get_by_test_id("paper-submit").click()
            given.append(kind.value)
        elif question["code"] == "CONFIRM_DECLARATION":
            form.get_by_test_id("answer-no").click()
        elif name == "fee_concession":
            form.get_by_test_id("answer-yes" if who == "ravi" else "answer-no").click()
        else:
            form.get_by_test_id("answer-input").fill(typed[name])
            form.get_by_test_id("answer-submit").click()
        settled(phone, who, question["question_id"])
    raise AssertionError(f"{who} is still asked for more after {given}")


def settled(phone: Phone, who: str, question_id: str) -> None:
    """The answer has arrived, and the screen has caught up with it."""
    for _ in range(100):
        if question_id not in [q["question_id"] for q in open_questions(phone, who)[1]]:
            phone.page.reload()
            return
        phone.page.wait_for_timeout(200)
    raise AssertionError(f"the answer to {question_id} did not arrive")


def approve(phone: Phone, who: str, action: str, name: str = "") -> None:
    """Open the waiting approval from the home screen, read it and say yes."""
    phone.go(f"/{who}")
    link = f'[data-action="{action}"]'
    if action == "ACTIVATE_SKILL":
        phone.click("approval-link", link)
    else:
        # Where each value came from arrives after the form. Until then the page names no paper.
        with phone.page.expect_response(lambda r: "/cases/" in r.url and r.ok, timeout=STEP):
            phone.click("approval-link", link)
        phone.page.wait_for_timeout(300)
    expect(phone.at("preview")).to_be_visible(timeout=STEP)
    for box in phone.page.locator('[data-testid^="declaration-"]').all():
        box.check()
    if name:
        phone.shot(name)
    phone.click("approve-yes")
    expect(phone.at("approve-result")).to_be_visible(timeout=STEP)


def event(phone: Phone, code: str, times: int = 1) -> None:
    rows = phone.page.locator(f'[data-testid="timeline"] li[data-code="{code}"]')
    expect(rows).to_have_count(times, timeout=STEP)


def decide(desk: Phone, outcome: str, lang: str, name: str = "") -> None:
    """The officer opens the newest filing, asks for a draft and records their own decision."""
    desk.go("/desk")
    desk.click("queue-item")
    expect(desk.at("filing")).to_be_visible(timeout=STEP)
    desk.at("letter-lang").select_option(lang)
    desk.click("make-draft")
    expect(desk.at("draft")).to_be_visible(timeout=STEP)
    desk.click("use-draft")
    desk.click(f"outcome-{outcome}")
    expect(desk.at("letter")).not_to_have_value("")
    if name:
        desk.shot(name)
    desk.click("record-decision")
    expect(desk.at("decision-recorded")).to_be_visible(timeout=STEP)


# --- the story -----------------------------------------------------------------------------


def test_j01_story_in_the_browser(stack: Stack, browser: Browser) -> None:
    SCREENS.mkdir(parents=True, exist_ok=True)
    for old in SCREENS.glob("[0-9][0-9]-*.png"):
        old.unlink()  # one folder, one run
    shots: list[Path] = []
    asha = open_phone(browser, stack, "hi", shots)
    asha.shot("start-hindi")
    ravi = open_phone(browser, stack, "en", shots)
    desk = open_phone(browser, stack, "en", shots)
    lab = open_phone(browser, stack, "en", shots)

    # Asha asks in Hindi, hands over the papers and approves what will be sent.
    case = tell(asha, "asha", "मेरा पीएफ निकलवा दो")
    asha.shot("asha-heard")
    asha.go(case)
    state(asha, "NEEDS_INPUT")
    asha.shot("asha-asked-for-paper")
    first_papers = answer_all(asha, "asha")
    assert "PASSBOOK" in first_papers
    approve(asha, "asha", "FILE", "asha-approve-filing")
    asha.go(case)
    state(asha, "FILED")
    asha.shot("asha-filed")

    # Three days later there is a reminder. Then the worker is killed, and another carries on.
    lab.go("/lab")
    lab.click("clock-3")
    expect(lab.at("clock-result").locator("li")).to_have_count(4, timeout=STEP)
    event(asha, "REMINDED")
    before = lab.at("worker").inner_text()
    lab.click("kill-worker")
    expect(lab.at("worker")).not_to_have_text(before, timeout=STEP)
    lab.shot("lab-clock-moved-worker-killed")

    # A clerk may look and not decide. The officer refuses.
    desk.go("/desk")
    desk.click("signin-clerk")
    desk.click("queue-item")
    expect(desk.at("clerk-cannot-decide")).to_be_visible(timeout=STEP)
    expect(desk.at("record-decision")).to_have_count(0)
    desk.shot("desk-clerk-cannot-decide")
    desk.click("signout")
    desk.click("signin-officer")
    expect(desk.at("desk-role", '[data-role="officer"]')).to_be_visible(timeout=STEP)
    decide(desk, "REFUSED", "hi-IN", "desk-officer-refuses")

    # The agent explains the refusal, asks for the paper that fixes it, and proves a check.
    event(asha, "REFUSED")
    if state(asha, "NEEDS_INPUT", "AWAITING_APPROVAL") == "NEEDS_INPUT":
        asha.shot("asha-refused-needs-letter")
        assert answer_all(asha, "asha") == ["SERVICE_LETTER"]
    event(asha, "CHECK_PROVEN")
    asha.shot("asha-check-proven")
    approve(asha, "asha", "ACTIVATE_SKILL", "asha-approve-check")

    # The office loses its reply to the second filing. The agent finds it and files once.
    lab.go("/lab")
    lab.click("drop-reply")
    expect(lab.page.locator(".done-note")).to_have_count(1, timeout=STEP)
    approve(asha, "asha", "REFILE", "asha-approve-refiling")
    asha.go(case)
    state(asha, "FILED")
    event(asha, "REPLY_LOST")
    event(asha, "FILED", times=2)
    asha.shot("asha-lost-reply-found")
    decide(desk, "ACCEPTED", "hi-IN", "desk-officer-accepts")
    state(asha, "DONE")
    expect(asha.at("receipt")).to_be_visible(timeout=STEP)
    asha.shot("asha-done-with-receipt")

    # She shares the check, which takes a separate yes.
    asha.go("/asha/skills")
    expect(asha.at("skill", '[data-status="supported"]')).to_have_count(1, timeout=STEP)
    asha.shot("asha-supported-check")
    asha.click("skill-publish")
    expect(asha.at("preview")).to_be_visible(timeout=STEP)
    asha.click("approve-yes")
    expect(asha.at("approve-result")).to_be_visible(timeout=STEP)

    # Ravi, in English, asks for it from her public page, which does not name her.
    ravi.go("/p/asha")
    expect(ravi.at("public-skill")).to_have_count(1, timeout=STEP)
    shown = ravi.page.locator("article, h1, [data-testid=agent-handle]").all_inner_texts()
    assert not re.search(r"asha|kumari|आशा|कुमारी|184500|NEELAM|SAGAR", " ".join(shown), re.I)
    ravi.shot("asha-public-profile")
    ravi.at("request-agent").select_option("ravi")
    ravi.at("request-task").select_option("PF_WITHDRAWAL")
    ravi.click("request-skill")
    expect(ravi.at("request-sent")).to_be_visible(timeout=STEP)
    ravi.go("/ravi/skills")
    expect(ravi.at("skill", '[data-status="candidate"]')).to_have_count(1, timeout=STEP)
    ravi.shot("ravi-borrowed-candidate")

    # It warns him before his first filing, he fixes the draft, and one filing is enough.
    ravi_case = tell(ravi, "ravi", "Please withdraw my provident fund")
    ravi.go(ravi_case)
    answer_all(ravi, "ravi")
    expect(ravi.at("warning", '[data-result="FAIL"]').first).to_be_visible(timeout=STEP)
    ravi.shot("ravi-warned-before-filing")
    expect(ravi.at("warning", '[data-result="FAIL"]')).to_have_count(1)
    ravi_case, problems = fix_the_gap(ravi, ravi_case)
    ravi.shot("ravi-corrected-from-letter")
    approve(ravi, "ravi", "FILE", "ravi-approve-filing")
    ravi.go(ravi_case)
    state(ravi, "FILED")
    decide(desk, "ACCEPTED", "en-IN")
    state(ravi, "DONE")
    event(ravi, "FILED")
    ravi.shot("ravi-done-first-time")

    # The exam rule changes. It touches Ravi, who claims the concession, and not Asha.
    asha_exam = tell(asha, "asha", "मेरा परीक्षा फ़ॉर्म भर दो")
    asha.go(asha_exam)
    answer_all(asha, "asha")
    approve(asha, "asha", "FILE")
    ravi_exam = tell(ravi, "ravi", "Please fill in my exam form")
    ravi.go(ravi_exam)
    answer_all(ravi, "ravi")
    approve(ravi, "ravi", "FILE")
    for phone, path in ((asha, asha_exam), (ravi, ravi_exam)):
        phone.go(path)
        state(phone, "FILED")
    lab.go("/lab")
    lab.click("change-rule")
    expect(lab.at("rule-result")).to_be_visible(timeout=STEP)
    event(asha, "NOTHING_TO_DO")
    state(asha, "FILED")
    asha.shot("asha-rule-change-nothing-to-do")
    event(ravi, "RULE_CHANGED")
    answer_all(ravi, "ravi")
    ravi.shot("ravi-rule-change-fix-waits")
    approve(ravi, "ravi", "AMEND", "ravi-approve-amendment")
    ravi.go(ravi_exam)
    state(ravi, "FILED")

    # Bad skills are turned away.
    lab.go("/lab")
    for kind in ("sentence", "link", "phone", "signature"):
        lab.click(f"bad-{kind}")
        expect(lab.at("bad-result").locator(".done-note")).to_be_visible(timeout=STEP)
        expect(lab.at("bad-result").locator(".problem")).to_have_count(0)
    expect(lab.at("counts").locator("li").first).to_be_visible(timeout=STEP)
    lab.shot("lab-bad-skill-refused-and-counts")

    # What the office holds, read from its own tables: one record for each yes, and all of it true.
    with psycopg.connect(stack.config["databases"]["office"]) as office:
        office.read_only = True
        held = office.execute(
            "SELECT citizen, payload FROM filings ORDER BY received_at"
        ).fetchall()
    assert Counter((who, payload["task"]) for who, payload in held) == {
        ("asha", "PF_WITHDRAWAL"): 2,  # refused, then accepted
        ("ravi", "PF_WITHDRAWAL"): 1,  # accepted the first time
        ("asha", "EXAM_FORM"): 1,
        ("ravi", "EXAM_FORM"): 2,  # filed, then amended for the new rule
    }
    assert not [payload["declarations"] for _, payload in held if payload["declarations"]]
    assert not problems, problems
    assert not [e for p in (asha, ravi, desk, lab) for e in p.errors]
    assert len(shots) >= 20


def fix_the_gap(phone: Phone, case: str) -> tuple[str, list[str]]:
    """Correct the dates from the service letter, which shows that Ravi had no gap.

    To say "there was a break" would silence the warning too, and would be false. If the screen
    offers no other way, that is the problem returned here. The letter then goes in by the API and
    Ravi asks again, so that the rest of the story can still be seen.
    """
    problems = []
    letter = next(p for p in PEOPLE["ravi"].papers if p.kind is DocKind.SERVICE_LETTER)
    if phone.at("paper-file").count():
        phone.at("paper-file").first.set_input_files(PEOPLE["ravi"].path(letter))
        phone.click("paper-submit")
    else:
        problems.append("the warning gives Ravi no way to add the service letter that corrects it")
        agent = phone.stack.config["agents"]["ravi"]
        httpx.post(
            f"{agent['url']}/papers",
            headers={"Authorization": f"Bearer {agent['owner_token']}"},
            files={"file": (letter.filename, PEOPLE["ravi"].path(letter).read_bytes())},
            data={"kind": letter.kind.value},
        ).raise_for_status()
        phone.click("cancel-case")
        phone.click("cancel-case-yes")
        state(phone, "CANCELLED")
        case = tell(phone, "ravi", "Please withdraw my provident fund")
        phone.go(case)
        answer_all(phone, "ravi")
    from_letter = {"move": "TAKE_FIELD_FROM_DOC", "field": "service_periods"}
    for _ in range(100):  # the agent has to read the letter and check the draft again
        moves = [m for w in case_of(phone, "ravi", case)["warnings"] for m in w["moves"]]
        at = [i for i, move in enumerate(moves) if from_letter.items() <= move.items()]
        if at:
            break
        phone.page.wait_for_timeout(200)
    assert at, f"the letter is on file and is not offered as a correction: {moves}"
    expect(phone.at("apply-fix")).to_have_count(len(moves), timeout=STEP)
    phone.at("apply-fix").nth(at[0]).click()
    expect(phone.at("warning", '[data-result="FAIL"]')).to_have_count(0, timeout=STEP)
    state(phone, "AWAITING_APPROVAL")
    return case, problems
