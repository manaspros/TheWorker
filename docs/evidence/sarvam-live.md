# Sarvam, live

Written by `scripts/sarvam_live.py` at 2026-12-24T20:36:39Z from the spending ledger. This run cost Rs 1.7836; the ledger stands at Rs 15.7723 of 200. People and papers are invented. Costs are worked out from the price list and the reported usage, before GST.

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
| bulbul | `bulbul:v4-flash` | `20261224_80d537c3-9967-45af-acd9-35c525c85099` | 2026-12-24T20:36:27Z | 0.038 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_8d9f0582-3d9c-4fc7-9d2e-55475dab1ec6` | 2026-12-24T20:36:27Z | 0.002163 | SETTLED 200 |
| document_ai_extract | `sarvam-vision-v1` | `d371b3b9-12fe-44e9-8137-807505ea18d1` | 2026-12-24T20:36:27Z | 1 | SETTLED 201 |
| document_ai_parse | `sarvam-vision-v1` | `d07576aa-c165-451b-ad9f-1965c8d53543` | 2026-12-24T20:36:28Z | 0.5 | SETTLED 201 |
| chat | `sarvam-105b` | `20261224_7a6b71ae-8f9d-43ae-b646-5b416d2b4862` | 2026-12-24T20:36:28Z | 0.001919 | SETTLED 200 |
| saaras | `saaras:v4` | `20261224_35f80d82-77dc-4c7c-86c9-9e6efd20ce58` | 2026-12-24T20:36:28Z | 0.016333 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_a6abb79c-1192-49b0-b04e-82b089717b31` | 2026-12-24T20:36:29Z | 0.001598 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_6cd96606-4f89-40a7-b4ba-d816bc504b08` | 2026-12-24T20:36:29Z | 0.001879 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_8ab60e56-7b39-463b-940d-3965372098d5` | 2026-12-24T20:36:29Z | 0.001899 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_1dc49a48-c444-4bcd-a8c6-a568abb04cf0` | 2026-12-24T20:36:29Z | 0.002959 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_5d802244-f8c2-48c4-8855-30668f233521` | 2026-12-24T20:36:29Z | 0.0168 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_4bb2dba4-f40c-476b-85f0-422f4027b1ed` | 2026-12-24T20:36:29Z | 0.000409 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_2a93dbc5-db39-4b80-b2f9-31c6306db930` | 2026-12-24T20:36:29Z | 0.000435 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_93eeefc4-4039-4205-b989-b90a85562373` | 2026-12-24T20:36:29Z | 0.005934 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_6a21aa24-6ac3-4377-b85a-7a04a209e234` | 2026-12-24T20:36:30Z | 0.001563 | SETTLED 200 |
| managed_agents | `sarvam-105b` | `22934156eb3e9413eb978c10b62e5462` | 2026-12-24T20:36:30Z | 0.038719 | SETTLED 202 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_3ea07d8c-ea32-43b2-90ad-5fc6e7f1bae2` | 2026-12-24T20:36:30Z | 0.001959 | SETTLED 200 |
| prism | `sarvam-prism` | `20261224_15248262-ea74-410e-b88f-05518f033909` | 2026-12-24T20:36:30Z | 0.001076 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_195701e0-d3bb-4a3a-aa5f-fcf199c45756` | 2026-12-24T20:36:30Z | 0.000495 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_f46dabc3-d648-4bf2-8a24-c5b2f96abaec` | 2026-12-24T20:36:30Z | 0.001939 | SETTLED 200 |
| translate | `sarvam-translate:v1` | `20261224_4cff248b-ea18-44c3-8a8e-88c1b6cec12b` | 2026-12-24T20:36:30Z | 0.042 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_e90838d5-eef1-4af2-b8df-818d5cec0cc5` | 2026-12-24T20:36:31Z | 0.01365 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_4bee629a-e9df-486d-b1f6-f97d5308c999` | 2026-12-24T20:36:31Z | 0.000496 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_bcd55501-a9bb-400a-bc47-c5e4292b70dc` | 2026-12-24T20:36:31Z | 0.02 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_1c68f2be-427e-45bf-8d0f-5b04584f3d52` | 2026-12-24T20:36:31Z | 0.0168 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_7453cdfc-377f-4850-878f-50aaefbe02a0` | 2026-12-24T20:36:32Z | 0.022 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_ce427428-c3ca-4f73-a20a-533ca0e27c09` | 2026-12-24T20:36:32Z | 0.0063 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_f0daed2e-bc6d-4a4c-8d65-9f42e8c58280` | 2026-12-24T20:36:33Z | 0.018 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_043e1202-d71c-415c-9957-ec27e2d512ef` | 2026-12-24T20:36:33Z | 0.001934 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_cf0d556a-c69c-4e02-ac80-bee6e3e4ca04` | 2026-12-24T20:36:33Z | 0.0063 | SETTLED 200 |
