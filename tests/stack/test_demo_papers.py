from __future__ import annotations

import pypdf
import pytest

from theworker.common import pii
from theworker.contracts import DocKind
from theworker.demo.people import PEOPLE, Paper, Person

PAPERS = [(person, paper) for person in PEOPLE.values() for paper in person.papers]


@pytest.mark.parametrize(
    ("person", "paper"), PAPERS, ids=[f"{p.citizen}-{d.filename}" for p, d in PAPERS]
)
def test_every_paper_reads_back_line_for_line_and_is_marked(person: Person, paper: Paper) -> None:
    path = person.path(paper)
    if paper.kind is DocKind.PHOTO:
        assert path.read_bytes().startswith(b"\xff\xd8\xff")
        return
    text = pypdf.PdfReader(path).pages[0].extract_text()
    lines = [line.strip() for line in text.splitlines()]
    assert lines[0].startswith("SIMULATED / नमूना")
    for label, value in paper.lines:
        assert f"{label}: {value}" in lines
    assert pii.scan(text) == []


def test_the_story_is_in_the_papers() -> None:
    codes = {
        value
        for paper in PEOPLE["meena"].papers
        for label, value in paper.lines
        if label == "Exam code"
    }
    assert len(codes) == 4
    certificates = [
        p.issued_on.isoformat()
        for p in PEOPLE["ravi"].papers
        if p.kind is DocKind.INCOME_CERTIFICATE
    ]
    assert min(certificates) < "2026-04-01" < max(certificates)
