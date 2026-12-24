# Sarvam, live

Written by `scripts/sarvam_live.py` at 2026-12-24T23:39:59Z from the spending ledger. This run cost Rs 1.7899; the ledger stands at Rs 23.6045 of 200. People and papers are invented. Costs are worked out from the price list and the reported usage, before GST.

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
| transliterate | one name in two scripts is PASS, two people are FAIL | OK |
| language_detection | a Roman-letter Hindi sentence is hi-IN; 'mera pf nikalwa do' alone came back as pa-IN, and the plan still answers in Hindi | OK |
| voice_agents | refused a number without consent | BLOCKED: needs a workspace key, an agent and a KYC phone number from the console |

## Calls

| Product | Model | Request ID | UTC time | Rs | Status |
|---|---|---|---|---|---|
| token_factory | `deepseekv4.1-flash-1214` | `20261224_2758b933-3885-41c8-8fa6-f72979726ef4` | 2026-12-24T23:39:47Z | 0.002053 | SETTLED 200 |
| bulbul | `bulbul:v4-flash` | `20261224_51b9f29a-8a6e-4408-937f-d48470b69408` | 2026-12-24T23:39:47Z | 0.038 | SETTLED 200 |
| document_ai_extract | `sarvam-vision-v1` | `5d9af992-905b-4044-b392-8b2d13e5e942` | 2026-12-24T23:39:47Z | 1 | SETTLED 201 |
| document_ai_parse | `sarvam-vision-v1` | `a907e8ca-0ec8-429e-a2b6-fb62c32780be` | 2026-12-24T23:39:47Z | 0.5 | SETTLED 201 |
| chat | `sarvam-105b` | `20261224_8e8e8788-ccb9-43b2-9c82-84842ba2e014` | 2026-12-24T23:39:48Z | 0.001899 | SETTLED 200 |
| saaras | `saaras:v4` | `20261224_5d8322d9-58fb-4818-9fbb-fd27073065db` | 2026-12-24T23:39:48Z | 0.016333 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_14bd765a-4418-4538-82b5-66e0f128e5ae` | 2026-12-24T23:39:48Z | 0.001598 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_6304383a-cc94-49bc-8566-620711b6176e` | 2026-12-24T23:39:49Z | 0.001799 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_df4e164f-21d3-4f99-b353-8b189a7c2560` | 2026-12-24T23:39:49Z | 0.001939 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_e7177d7c-4f9e-451b-aceb-8e60439a55e9` | 2026-12-24T23:39:49Z | 0.002959 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_e5eca30f-c10e-4d77-8802-35c18d58c235` | 2026-12-24T23:39:49Z | 0.0168 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_a05ee9d7-27bf-4036-9869-ed11b0a8e46d` | 2026-12-24T23:39:49Z | 0.000409 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_f2030786-3843-4821-b25d-8abd907d0e04` | 2026-12-24T23:39:49Z | 0.000435 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_4e9f5d26-39f2-4668-a697-0026c8fbee39` | 2026-12-24T23:39:49Z | 0.006316 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_e2d7fafb-d759-41b5-b120-09efdf43e0be` | 2026-12-24T23:39:49Z | 0.001563 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_ff2509b3-ec09-4eb8-ad3d-72f7612bde80` | 2026-12-24T23:39:49Z | 0.002069 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_0361063b-4b7d-4b1c-9dfb-3c48b91a4f37` | 2026-12-24T23:39:50Z | 0.001269 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_fd1b88f8-90a8-41e3-b577-d6e4c0945c4a` | 2026-12-24T23:39:50Z | 0.001984 | SETTLED 200 |
| prism | `sarvam-prism` | `20261224_d5fa525d-5bb1-4327-a24e-fdc67749476c` | 2026-12-24T23:39:50Z | 0.001076 | SETTLED 200 |
| translate | `sarvam-translate:v1` | `20261224_ddddb751-93b1-4c67-96f8-1e2dfb6c53d8` | 2026-12-24T23:39:50Z | 0.042 | SETTLED 200 |
| managed_agents | `sarvam-105b` | `2710a25fd1a3563b358d164c64a3c124` | 2026-12-24T23:39:50Z | 0.042074 | SETTLED 202 |
| transliterate | `transliterate` | `20261224_7102e252-581d-43e2-bd96-87b78e8ed53b` | 2026-12-24T23:39:50Z | 0.02 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_654f07fa-044d-4780-a401-e5f59308dd5e` | 2026-12-24T23:39:50Z | 0.0161 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_87296e67-0e86-4adb-9722-53f1833f9175` | 2026-12-24T23:39:51Z | 0.0168 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_d9e81da1-32cf-495f-aed2-e3a1ef08dcf3` | 2026-12-24T23:39:51Z | 0.022 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_a46a3b20-cecd-45d5-828c-8ede8b2da636` | 2026-12-24T23:39:51Z | 0.0063 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_2946815c-5743-4cec-ae6f-621e5fb08e8d` | 2026-12-24T23:39:51Z | 0.018 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_339a8957-dd61-4466-ae81-f6f58ee94f2d` | 2026-12-24T23:39:52Z | 0.001849 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_3f99d2eb-2699-403e-b3b8-119ca19545b1` | 2026-12-24T23:39:52Z | 0.0063 | SETTLED 200 |
