# Sarvam, live

Written by `scripts/sarvam_live.py` at 2026-12-24T23:27:18Z from the spending ledger. This run cost Rs 1.7452; the ledger stands at Rs 20.3639 of 200. People and papers are invented. Costs are worked out from the price list and the reported usage, before GST.

| Product | What was checked | Status |
|---|---|---|
| managed_agents | mirrored a skill, fixed the draft with our tools, removed it | OK |
| bulbul | spoke the Hindi PF request, and Saaras understood it | OK |
| saaras | heard Bulbul's audio as Hindi and as a PF request | OK |
| chat | planned PF_WITHDRAWAL from the transcript | OK |
| token_factory | asked in Hindi, English and mixed; 105B understood all three | OK |
| document_ai_parse | read the demo passbook; every field equals what was printed | OK |
| document_ai_extract | two fields right; the absent nominee is 'not found' | OK |
| chat | its check fails on the refused filing and passes on the fixed one | OK |
| chat | its tool loop found the one move that fixes the draft | OK |
| prism | sorted the Hindi refusal letter as SERVICE_GAP | OK |
| translate | the English sentence keeps 'pension' and 'stopped' | OK |
| transliterate | step 'names' | FAILED: the same person gave CANNOT_TELL |
| language_detection | a Roman-letter Hindi sentence is hi-IN; 'mera pf nikalwa do' alone came back as pa-IN, and the plan still answers in Hindi | OK |
| voice_agents | refused a number without consent | BLOCKED: needs a workspace key, an agent and a KYC phone number from the console |

## Calls

| Product | Model | Request ID | UTC time | Rs | Status |
|---|---|---|---|---|---|
| token_factory | `deepseekv4.1-flash-1214` | `20261224_ecc1a27c-2d63-43b1-a62e-62313457e444` | 2026-12-24T23:27:08Z | 0.002108 | SETTLED 200 |
| bulbul | `bulbul:v4-flash` | `20261224_ce7f11dc-e748-4bce-8aa1-05b1ef5b8eb4` | 2026-12-24T23:27:08Z | 0.038 | SETTLED 200 |
| document_ai_extract | `sarvam-vision-v1` | `b691ee38-d982-412c-af39-289691f5e4dd` | 2026-12-24T23:27:08Z | 1 | SETTLED 201 |
| document_ai_parse | `sarvam-vision-v1` | `08639214-28e4-4943-913f-752b2cfd1d39` | 2026-12-24T23:27:08Z | 0.5 | SETTLED 201 |
| chat | `sarvam-105b` | `20261224_ca78fb63-f35a-4e33-b1ac-4c9c73782637` | 2026-12-24T23:27:09Z | 0.001839 | SETTLED 200 |
| saaras | `saaras:v4` | `20261224_66c35235-3a3c-4cde-835c-af4f5c1ad2c7` | 2026-12-24T23:27:09Z | 0.016333 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_5ee43135-b93e-41c8-a03d-7fdf0f635f9f` | 2026-12-24T23:27:09Z | 0.001598 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_a737c26d-4fb3-45f5-bec1-12782b7e807f` | 2026-12-24T23:27:09Z | 0.001839 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_2de6bf2c-45d5-4227-bb04-d7710b27407c` | 2026-12-24T23:27:09Z | 0.001899 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_ef7b7d17-3f10-48d6-a1a2-6dab08b3186c` | 2026-12-24T23:27:10Z | 0.002939 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_f5aab995-b566-4f73-88f5-40c60c00e1cf` | 2026-12-24T23:27:10Z | 0.0168 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_615f736d-7ee1-450c-99ca-240bd8b44feb` | 2026-12-24T23:27:10Z | 0.000409 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_4d5a91ea-2d4c-4bdc-aa7b-913dca206865` | 2026-12-24T23:27:10Z | 0.006246 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_01c0667c-6e16-4d14-86bf-ca5d5e503edb` | 2026-12-24T23:27:10Z | 0.000435 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_9c29f1a9-3e4a-4392-92b4-e001b59a8ddc` | 2026-12-24T23:27:10Z | 0.002124 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_40cd6bcd-2c8f-4bcd-8b07-17d6841f9729` | 2026-12-24T23:27:10Z | 0.001563 | SETTLED 200 |
| managed_agents | `sarvam-105b` | `715b02466c6466732fa00d2fba68d147` | 2026-12-24T23:27:11Z | 0.038674 | SETTLED 202 |
| prism | `sarvam-prism` | `20261224_803693ab-a027-43c3-b57c-8c942f548dbc` | 2026-12-24T23:27:11Z | 0.001076 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_d78a65a5-73a5-4760-a8c9-eb057e8cf897` | 2026-12-24T23:27:11Z | 0.001919 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_ea82e2fa-1d37-467c-aa31-d15357d8578a` | 2026-12-24T23:27:11Z | 0.000495 | SETTLED 200 |
| translate | `sarvam-translate:v1` | `20261224_669d32e5-7436-410e-a421-4538bcf0cf26` | 2026-12-24T23:27:11Z | 0.042 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_f385830e-b744-49a8-a8dc-f0e890434be0` | 2026-12-24T23:27:11Z | 0.000646 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_ddd7bdb2-d2ad-4063-b768-8e00f38f9883` | 2026-12-24T23:27:11Z | 0.01505 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_ff1bced2-32d0-4f8a-94d2-be88da2bfcfe` | 2026-12-24T23:27:11Z | 0.02 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_666f3097-171f-4738-9e0b-3124ea871df3` | 2026-12-24T23:27:11Z | 0.0168 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_440fd162-1d8c-4919-9a77-da143b1be8c4` | 2026-12-24T23:27:12Z | 0.0063 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_405e27f2-c1ab-44b4-8cc8-6ac75cb3fed3` | 2026-12-24T23:27:13Z | 0.001829 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_3793f942-76c0-4890-97ba-b8d9d4445056` | 2026-12-24T23:27:13Z | 0.0063 | SETTLED 200 |
