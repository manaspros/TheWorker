from __future__ import annotations

from collections import Counter
from datetime import date
from itertools import pairwise

import pytest

from theworker.agent import names
from theworker.compare import cases, truth
from theworker.compare.cases import MIX, Case, Situation, Split
from theworker.compare.run import private_values
from theworker.contracts import (
    AddDeclaration,
    CheckResult,
    Declaration,
    FieldName,
    ServicePeriod,
    Task,
)
from theworker.office import draft as office

ALL = cases.generate()
LEARN = [c for c in ALL if c.split is Split.LEARN]
HELD_OUT = [c for c in ALL if c.split is Split.HELD_OUT]

FIRST = cases.generate(cases.ROUND_1)

# Changing a case set after seeing a result would make the result worthless.
DIGEST_1 = "98e3d1386329fb10106f22b3c047b9b83e90e98ccc327688aeace07f48e79034"
DIGEST_2 = "e8d1f36db2c0a0109abb27e8ac636f09f638991ce43b70f968ac727989012a71"


def test_k01_the_case_sets_are_the_ones_that_were_fixed_in_advance() -> None:
    assert cases.digest(FIRST) == DIGEST_1
    assert cases.digest(ALL) == DIGEST_2
    assert cases.digest(cases.generate()) == DIGEST_2


def test_k01_round_two_repeats_no_value_of_round_one() -> None:
    first, second = cases.Used.by(FIRST), cases.Used.by(ALL)
    assert not first.amounts & second.amounts
    assert not first.codes & second.codes
    assert not first.days & second.days
    # No gap, and the edge of the rule.
    assert first.gaps & second.gaps == {0, truth.LONGEST_GAP_DAYS}
    names = [{n for c in part for n in c.given_names} for part in (FIRST, ALL)]
    assert not names[0] & names[1]
    surnames = [{w for row in part for w in row} for part in (truth.FAMILY_1, truth.FAMILY_2)]
    assert not surnames[0] & surnames[1]
    ids = [{c.case_id for c in part} for part in (FIRST, ALL)]
    assert not ids[0] & ids[1]


def test_k01_both_rounds_have_the_same_mix() -> None:
    mixes = [Counter((c.situation, c.split, c.wording) for c in part) for part in (FIRST, ALL)]
    assert mixes[0] == mixes[1]
    kinds = [
        Counter(
            (names.match(a, b), names.match(a, c), names.match(a, d)) for a, b, c, d in families
        )
        for families in (truth.FAMILY_1, truth.FAMILY_2)
    ]
    # The new surnames are as hard for our own matcher as the old ones were, and no harder.
    assert kinds[0] == kinds[1]
    for pool in (truth.GIVEN_1, truth.GIVEN_2):
        assert {names.match(a, b) for a, b in pool.items()} == {CheckResult.PASS}


def test_k01_sixty_cases_split_forty_and_twenty() -> None:
    assert (len(ALL), len(LEARN), len(HELD_OUT)) == (60, 40, 20)
    assert len({c.case_id for c in ALL}) == 60
    for situation, counts in MIX.items():
        have = Counter(c.split for c in ALL if c.situation is situation)
        assert (have[Split.LEARN], have[Split.HELD_OUT]) == counts


def test_k01_nothing_private_is_shared_between_the_two_sets() -> None:
    learned = {v for c in LEARN for v in private_values(c)}
    held = {v for c in HELD_OUT for v in private_values(c)}
    assert not learned & held
    assert not {c.draft.model_dump_json() for c in LEARN} & {
        c.draft.model_dump_json() for c in HELD_OUT
    }
    # Nor the length of any gap, which would make a held-out case a copy with new names.
    gaps = [{truth.longest_break(c.draft) for c in part} - {0} for part in (LEARN, HELD_OUT)]
    assert not gaps[0] & gaps[1]


def test_case_numbers_do_not_give_the_split_away() -> None:
    order = [c.split for c in ALL]
    changes = sum(a is not b for a, b in pairwise(order))
    assert changes > 15


@pytest.mark.parametrize("case", [*FIRST, *ALL], ids=lambda c: c.case_id)
def test_labels_ground_truth_and_the_simulated_office_agree(case: Case) -> None:
    """The office's rules were coded by someone else from the same page of CONTRACTS.md."""
    found = truth.faults(case.draft)
    assert bool(found) == bool(case.remedy)
    assert len(found) <= 1
    assert bool(office.apply_rules(case.draft, case.draft.edition)) == bool(found)
    fixed, idle = cases.apply_moves(case, case.remedy)
    assert truth.faults(fixed) == []
    assert office.apply_rules(fixed, fixed.edition) == []
    assert idle == []


def test_the_mix_covers_what_the_comparison_needs() -> None:
    clean = [c for c in HELD_OUT if not truth.faults(c.draft)]
    assert len(clean) == 9
    kinds = {f for c in HELD_OUT for f in truth.faults(c.draft)}
    assert len(kinds) >= 5
    assert any(c.draft.edition == "2026-B" for c in HELD_OUT)
    # Held-out cases on which a slightly wrong lesson would warn for nothing.
    assert 60 in {truth.longest_break(c.draft) for c in clean}
    traps = {Situation.PF_SHORT_GAP, Situation.PF_DECLARED_GAP, Situation.EXAM_NO_CONCESSION}
    assert traps <= {c.situation for c in clean}


@pytest.mark.parametrize("situation", [Situation.PF_WRONG_DATE, Situation.PF_WRONG_HOLDER])
def test_a_person_does_not_sign_a_false_declaration(situation: Situation) -> None:
    for case in (c for c in ALL if c.situation is situation):
        for declaration in Declaration:
            move = AddDeclaration(move="ADD_DECLARATION", declaration=declaration)
            filed, idle = cases.apply_moves(case, [move])
            assert filed == case.draft
            assert idle == [move]


@pytest.mark.parametrize(("days", "refused"), [(59, False), (60, False), (61, True)])
def test_the_gap_rule_at_its_edge(days: int, refused: bool) -> None:
    case = next(c for c in ALL if c.situation is Situation.PF_CLEAN)
    start = date.fromordinal(date(2020, 1, 31).toordinal() + days + 1)
    periods = [
        ServicePeriod(employer_code="EMP-A", start=date(2020, 1, 1), end=date(2020, 1, 31)),
        ServicePeriod(employer_code="EMP-B", start=start, end=date(2022, 1, 1)),
    ]
    fields = {**case.draft.fields, FieldName.SERVICE_PERIODS: periods}
    payload = case.draft.model_copy(update={"fields": fields})
    assert (truth.Fault.SERVICE_GAP in truth.faults(payload)) is refused


def test_letters_are_simulated_and_never_name_the_fault_code() -> None:
    for case in ALL:
        if not truth.faults(case.draft):
            with pytest.raises(ValueError, match="accepts"):
                truth.refusal_letter(case.draft, case.wording)
            continue
        letter = truth.refusal_letter(case.draft, case.wording)
        assert letter.startswith("SIMULATED LETTER")
        assert "{" not in letter
        assert not any(f.value in letter for f in truth.Fault)


def test_both_tasks_are_in_both_sets() -> None:
    for part in (LEARN, HELD_OUT):
        assert {c.draft.task for c in part} == set(Task)
