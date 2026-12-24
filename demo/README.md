# Demo people and papers (SIMULATED / नमूना)

Every person, employer, bank, board and number here is invented. The people are listed in
`src/theworker/demo/people.py`; the papers are in `demo/papers/<citizen>/`. Regenerate them with
`uv run playwright install chromium` once, then `uv run python -m theworker.demo.render`.

## Labels

Each PDF has a real text layer. Every fact is one `Label: value` line. Labels are spelled exactly
as below and do not change. Dates are `YYYY-MM-DD`, amounts are whole rupees with no separators.
Every paper has `Paper:` (the `DocKind`) and `Issued on:`.

| `DocKind` | Label | Value | `FieldName` it feeds |
|---|---|---|---|
| all | `Paper` | `PASSBOOK`, `SERVICE_LETTER`, ... | |
| all | `Issued on` | date | `Attachment.issued_on` |
| PASSBOOK | `Member name` | text | `member_name` |
| PASSBOOK | `Service period` (one line per job) | `EMP-XXXX YYYY-MM-DD to YYYY-MM-DD` | `service_periods` |
| PASSBOOK | `Passbook balance` | integer | `passbook_balance` |
| SERVICE_LETTER | `Member name` | text | `member_name` |
| SERVICE_LETTER | `Employer code` | `EMP-XXXX` | `service_periods` |
| SERVICE_LETTER | `Date of joining` | date | `service_periods` (start) |
| SERVICE_LETTER | `Last working day` | date | `service_periods` (end) |
| BANK_PROOF | `Account holder name` | text, may be in Devanagari | `account_holder_name` |
| BANK_PROOF | `Account number` | `SIM-BANK-...` | |
| MARKSHEET | `Candidate name` | text | `candidate_name` |
| MARKSHEET | `Name on mark sheet` | text | `marksheet_name` |
| MARKSHEET | `Exam code` | `SIM-...` | `exam_code` |
| MARKSHEET | `Fee concession claimed` | `yes` or `no` | `fee_concession` |
| INCOME_CERTIFICATE | `Certificate holder` | text | |
| INCOME_CERTIFICATE | `Annual family income` | integer | |

`PHOTO` is a JPEG drawing with no text layer and no face.

## Who has what

| Citizen | Papers | What they show |
|---|---|---|
| asha | `passbook.pdf`, `service_letter.pdf`, `bank_proof.pdf`, `photo.jpg`, `marksheet.pdf` | The passbook ends job 1 on 2023-03-31 and starts job 2 on 2023-07-01 (91 days between). The service letter shows job 1 ended on 2023-06-30. The bank proof is in Devanagari. No fee concession. |
| ravi | `passbook.pdf`, `service_letter.pdf`, `bank_proof.pdf`, `photo.jpg`, `marksheet.pdf`, `income_certificate_2025.pdf`, `income_certificate_2026.pdf` | The same kind of gap with other employers: passbook end 2022-07-31, next start 2022-11-01, real end 2022-10-31. Claims the fee concession. One income certificate is old, one is issued after 2026-04-01. |
| meena | `marksheet_clerk.pdf`, `marksheet_library.pdf`, `marksheet_survey.pdf`, `marksheet_stores.pdf`, `photo.jpg` | One mark sheet for each of four exam forms, with four exam codes. |
