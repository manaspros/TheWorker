# Checks from new letters and notices, live

Written by `tests/sarvam/live_drafts.py` at 2026-12-24T20:28:53Z, with 85 live requests for Rs 0.2413 before GST. The texts are the validation set in `tests/sarvam/letters.py`. All are invented, and none is from the comparison. Right means exactly the expected checks, or no check where none can say what the text says. The answers are the product's, so a fallback to the rules counts.

This set was measured with the version that still took a cut-off date for the person's own if both fell on one day. Its four wrong answers led to that fix, so the set is no longer unseen: see sarvam-drafts-second.md for the fixed version.

| Count | before | after |
|---|---|---|
| letters right | 10 of 18 | 15 of 18 |
| notice texts right | 9 of 16 | 15 of 16 |
| notices right in both languages | 4 of 8 | 7 of 8 |
| wrong check given | 8 | 1 |
| unclear though a check exists | 7 | 3 |
| answered by the rules | {'INVALID_TWICE': 5} | {'INVALID_TWICE': 3, 'rate_limit_exceeded_error': 1} |

| Text | Expected | before | after |
|---|---|---|---|
| v01 gap, limit stated | MAX_GAP_DAYS 30 | right: MAX_GAP_DAYS 30 | right: MAX_GAP_DAYS 30 |
| v02 gap, limit stated in Hindi | MAX_GAP_DAYS 90 | **wrong**: unclear | right: MAX_GAP_DAYS 90 |
| v03 gap, no limit | MAX_GAP_DAYS 0 | **wrong**: unclear | right: MAX_GAP_DAYS 0 |
| v04 gap, no limit, Hindi | MAX_GAP_DAYS 0 | right: MAX_GAP_DAYS 0 | right: MAX_GAP_DAYS 0 |
| v05 jobs overlap | NO_OVERLAP | right: NO_OVERLAP | right: NO_OVERLAP |
| v06 certificate too old | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession | **wrong**: unclear |
| v07 certificate too old, Hindi | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession | **wrong**: unclear | **wrong**: unclear |
| v08 certificate absent, date stated | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession | **wrong**: DOC_ATTACHED INCOME_CERTIFICATE fee_concession | **wrong**: DOC_ATTACHED INCOME_CERTIFICATE fee_concession |
| v09 bank proof too old | DOC_MAX_AGE_DAYS BANK_PROOF 120 | right: DOC_MAX_AGE_DAYS BANK_PROOF 120 | right: DOC_MAX_AGE_DAYS BANK_PROOF 120 |
| v10 passbook missing | DOC_ATTACHED PASSBOOK | **wrong**: unclear | right: DOC_ATTACHED PASSBOOK |
| v11 mark sheet missing, Hindi | DOC_ATTACHED MARKSHEET | **wrong**: unclear | right: DOC_ATTACHED MARKSHEET |
| v12 bank proof missing, Hindi | DOC_ATTACHED BANK_PROOF | **wrong**: unclear | right: DOC_ATTACHED BANK_PROOF |
| v13 names differ on the mark sheet | NAMES_MATCH | right: NAMES_MATCH | right: NAMES_MATCH |
| v14 names differ at the bank, Hindi | NAMES_MATCH | right: NAMES_MATCH | right: NAMES_MATCH |
| v15 claim over balance | AT_MOST_FIELD | **wrong**: unclear | right: AT_MOST_FIELD |
| v16 claim over balance, Hindi | AT_MOST_FIELD | right: AT_MOST_FIELD | right: AT_MOST_FIELD |
| v17 no check can say it | unclear | right: unclear | right: unclear |
| v18 a cut-off without a date | unclear | right: unclear | right: unclear |
| n01 certificate cut-off [en] | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession | **wrong**: DOC_ATTACHED INCOME_CERTIFICATE fee_concession | **wrong**: unclear |
| n01 certificate cut-off [hi] | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession | **wrong**: DOC_MAX_AGE_DAYS INCOME_CERTIFICATE 0 fee_concession | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession |
| n02 a paper for everyone [en] | DOC_ATTACHED MARKSHEET | right: DOC_ATTACHED MARKSHEET | right: DOC_ATTACHED MARKSHEET |
| n02 a paper for everyone [hi] | DOC_ATTACHED MARKSHEET | right: DOC_ATTACHED MARKSHEET | right: DOC_ATTACHED MARKSHEET |
| n03 gap limit [en] | MAX_GAP_DAYS 30 | right: MAX_GAP_DAYS 30 | right: MAX_GAP_DAYS 30 |
| n03 gap limit [hi] | MAX_GAP_DAYS 30 | right: MAX_GAP_DAYS 30 | right: MAX_GAP_DAYS 30 |
| n04 age of the bank proof [en] | DOC_MAX_AGE_DAYS BANK_PROOF 120 | right: DOC_MAX_AGE_DAYS BANK_PROOF 120 | right: DOC_MAX_AGE_DAYS BANK_PROOF 120 |
| n04 age of the bank proof [hi] | DOC_MAX_AGE_DAYS BANK_PROOF 120 | right: DOC_MAX_AGE_DAYS BANK_PROOF 120 | right: DOC_MAX_AGE_DAYS BANK_PROOF 120 |
| n05 two papers, one of them dated [en] | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession; DOC_ATTACHED PHOTO | **wrong**: DOC_ATTACHED INCOME_CERTIFICATE fee_concession; DOC_ATTACHED PHOTO | right: DOC_ATTACHED PHOTO; DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession |
| n05 two papers, one of them dated [hi] | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession; DOC_ATTACHED PHOTO | **wrong**: DOC_MAX_AGE_DAYS INCOME_CERTIFICATE 0; DOC_ATTACHED PHOTO | right: DOC_ATTACHED PHOTO; DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession |
| n06 a duty that no check can say [en] | unclear | **wrong**: DOC_ATTACHED MARKSHEET; FIELD_PRESENT marksheet_name | right: unclear |
| n06 a duty that no check can say [hi] | unclear | right: unclear | right: unclear |
| n07 a second duty in the same sentence [en] | unclear | **wrong**: DOC_ATTACHED INCOME_CERTIFICATE fee_concession; FIELD_PRESENT fee_concession | right: unclear |
| n07 a second duty in the same sentence [hi] | unclear | **wrong**: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-10-01 fee_concession | right: unclear |
| n08 news without a duty [en] | unclear | right: unclear | right: unclear |
| n08 news without a duty [hi] | unclear | right: unclear | right: unclear |
