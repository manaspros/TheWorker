# Checks from new letters and notices, live

Written by `tests/sarvam/live_drafts.py` at 2026-12-24T20:36:06Z, with 46 live requests for Rs 0.1600 before GST. The texts are the second set in `tests/sarvam/letters.py`. All are invented, and none is from the comparison. Right means exactly the expected checks, or no check where none can say what the text says. The answers are the product's, so a fallback to the rules counts.

These texts were written before the last fix and measured after it. This is the second run of the set, on the same product code: in the first, notices m02 and m03 were given to the exam form by mistake, and the fixed version answered unclear to both. All other answers of the fixed version were right in that run too.

| Count | before | after |
|---|---|---|
| letters right | 5 of 12 | 12 of 12 |
| notice texts right | 2 of 8 | 7 of 8 |
| notices right in both languages | 0 of 4 | 3 of 4 |
| wrong check given | 8 | 0 |
| unclear though a check exists | 5 | 1 |
| answered by the rules | {'INVALID_TWICE': 3} | {'INVALID_TWICE': 1} |

| Text | Expected | before | after |
|---|---|---|---|
| w01 cut-off, not earlier than | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | **wrong**: DOC_MAX_AGE_DAYS INCOME_CERTIFICATE 0 | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession |
| w02 cut-off, older ones refused | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | **wrong**: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession |
| w03 cut-off, Hindi, older ones refused | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | **wrong**: unclear | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession |
| w04 cut-off, Hindi, absent | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | **wrong**: DOC_ATTACHED INCOME_CERTIFICATE fee_concession | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession |
| w05 cut-off on a passbook | DOC_ISSUED_ON_OR_AFTER PASSBOOK 2026-08-01 | right: DOC_ISSUED_ON_OR_AFTER PASSBOOK 2026-08-01 | right: DOC_ISSUED_ON_OR_AFTER PASSBOOK 2026-08-01 |
| w06 gap, limit stated, two jobs named | MAX_GAP_DAYS 75 | right: MAX_GAP_DAYS 75 | right: MAX_GAP_DAYS 75 |
| w07 gap, no limit, Hindi | MAX_GAP_DAYS 0 | **wrong**: unclear | right: MAX_GAP_DAYS 0 |
| w08 photograph missing | DOC_ATTACHED PHOTO | **wrong**: unclear | right: DOC_ATTACHED PHOTO |
| w09 passbook missing, Hindi | DOC_ATTACHED PASSBOOK | **wrong**: unclear | right: DOC_ATTACHED PASSBOOK |
| w10 names differ at the bank | NAMES_MATCH | right: NAMES_MATCH | right: NAMES_MATCH |
| w11 claim over balance | AT_MOST_FIELD | right: AT_MOST_FIELD | right: AT_MOST_FIELD |
| w12 no check can say it | unclear | right: unclear | right: unclear |
| m01 cut-off, from a date [en] | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession |
| m01 cut-off, from a date [hi] | DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | **wrong**: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 | right: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession |
| m02 cut-off on a passbook [en] | DOC_ISSUED_ON_OR_AFTER PASSBOOK 2026-08-01 | **wrong**: unclear | right: DOC_ISSUED_ON_OR_AFTER PASSBOOK 2026-08-01 |
| m02 cut-off on a passbook [hi] | DOC_ISSUED_ON_OR_AFTER PASSBOOK 2026-08-01 | right: DOC_ISSUED_ON_OR_AFTER PASSBOOK 2026-08-01 | **wrong**: unclear |
| m03 names and a gap [en] | NAMES_MATCH; MAX_GAP_DAYS 75 | **wrong**: MAX_GAP_DAYS 75 | right: MAX_GAP_DAYS 75; NAMES_MATCH |
| m03 names and a gap [hi] | NAMES_MATCH; MAX_GAP_DAYS 75 | **wrong**: AT_MOST_FIELD; MAX_GAP_DAYS 75 | right: MAX_GAP_DAYS 75; NAMES_MATCH |
| m04 a cut-off and a payment [en] | unclear | **wrong**: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | right: unclear |
| m04 a cut-off and a payment [hi] | unclear | **wrong**: DOC_ISSUED_ON_OR_AFTER INCOME_CERTIFICATE 2026-11-05 fee_concession | right: unclear |
