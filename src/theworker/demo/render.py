"""Print the demo papers with Chromium, so that Devanagari is shaped the way people read it."""

from __future__ import annotations

from html import escape

from playwright.sync_api import sync_playwright

from theworker.contracts import DocKind
from theworker.demo.people import PEOPLE, Paper, Person

_TITLES = {
    DocKind.PASSBOOK: "Provident fund passbook",
    DocKind.SERVICE_LETTER: "Service letter",
    DocKind.BANK_PROOF: "Sahyog Bank (simulated) account proof",
    DocKind.MARKSHEET: "Mark sheet, Simulated Exam Board",
    DocKind.INCOME_CERTIFICATE: "Income certificate",
}

_STYLE = """
body { font-family: "Nirmala UI", "Noto Sans Devanagari", sans-serif; margin: 48px; }
.mark { border: 3px solid #b00; color: #b00; padding: 6px 12px; font-size: 20px; }
h1 { font-size: 20px; } p { font-size: 15px; margin: 8px 0; }
"""


def _page(paper: Paper) -> str:
    lines = "".join(f"<p>{escape(label)}: {escape(value)}</p>" for label, value in paper.lines)
    return (
        f'<!doctype html><meta charset="utf-8"><style>{_STYLE}</style>'
        f'<div class="mark">SIMULATED / नमूना — not a real document</div>'
        f"<h1>{escape(_TITLES[paper.kind])}</h1>{lines}"
    )


def _photo(person: Person) -> str:
    # Flat shapes only: a placeholder that nobody could take for a face.
    return (
        '<!doctype html><meta charset="utf-8"><body style="margin:0;font-family:Nirmala UI">'
        '<svg width="300" height="380" xmlns="http://www.w3.org/2000/svg">'
        '<rect width="300" height="380" fill="#dfe6ee"/>'
        '<rect x="90" y="70" width="120" height="120" fill="#8a9bb0"/>'
        '<rect x="50" y="210" width="200" height="90" fill="#8a9bb0"/>'
        '<text x="150" y="335" text-anchor="middle" font-size="22" fill="#b00">'
        "SIMULATED / नमूना</text>"
        '<text x="150" y="365" text-anchor="middle" font-size="16">'
        f"placeholder: {escape(person.citizen)}</text></svg>"
    )


def main() -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 300, "height": 380})
        for person in PEOPLE.values():
            for paper in person.papers:
                target = person.path(paper)
                target.parent.mkdir(parents=True, exist_ok=True)
                if paper.kind is DocKind.PHOTO:
                    page.set_content(_photo(person))
                    page.screenshot(path=target, type="jpeg", quality=85)
                else:
                    page.set_content(_page(paper))
                    page.pdf(path=target, format="A4")
                print(target)
        browser.close()


if __name__ == "__main__":
    main()
