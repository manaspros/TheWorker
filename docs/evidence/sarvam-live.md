# Sarvam, live

Written by `scripts/sarvam_live.py` at 2026-12-24T22:42:03Z from the spending ledger. This run cost Rs 1.7822; the ledger stands at Rs 18.6187 of 200. People and papers are invented. Costs are worked out from the price list and the reported usage, before GST.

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
| bulbul | `bulbul:v4-flash` | `20261224_f840608a-35a8-4834-80a2-d5beee678d7e` | 2026-12-24T22:41:51Z | 0.038 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_2b2900a6-5052-4968-860d-f635c5c3df19` | 2026-12-24T22:41:51Z | 0.002163 | SETTLED 200 |
| document_ai_extract | `sarvam-vision-v1` | `479e72e6-40e9-4ba4-9b0d-fe00dfee0736` | 2026-12-24T22:41:51Z | 1 | SETTLED 201 |
| document_ai_parse | `sarvam-vision-v1` | `b7353dcb-ebb1-4407-9a1f-737029c29d6d` | 2026-12-24T22:41:51Z | 0.5 | SETTLED 201 |
| chat | `sarvam-105b` | `20261224_2a57fec5-704e-41b4-a6e6-39448afb2445` | 2026-12-24T22:41:52Z | 0.001919 | SETTLED 200 |
| saaras | `saaras:v4` | `20261224_a347ddfa-fb63-4efc-a3aa-7b60f2c73144` | 2026-12-24T22:41:52Z | 0.016333 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_87b684ca-7b6b-4f41-a680-7ce03517affb` | 2026-12-24T22:41:52Z | 0.001433 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_11219bcf-4ec4-4033-9dcd-75d0014d7906` | 2026-12-24T22:41:52Z | 0.001839 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_51ed37db-cc95-4438-a938-ce82a3300825` | 2026-12-24T22:41:52Z | 0.001849 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_c90e5e68-63e1-483e-98e8-3b067d06f6ba` | 2026-12-24T22:41:52Z | 0.002919 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_9c67c829-0076-4fbb-9546-fc00dd858eb8` | 2026-12-24T22:41:52Z | 0.01085 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_fddd221d-ab98-4494-93c9-2013af745372` | 2026-12-24T22:41:53Z | 0.000409 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_9ee6e62d-9e83-4ea1-85b3-0ec8151f6dd4` | 2026-12-24T22:41:53Z | 0.000435 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_eb432781-4487-4060-bd54-34320fd0504c` | 2026-12-24T22:41:53Z | 0.001563 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_da2900bd-ab56-40b7-b205-138dd94bd819` | 2026-12-24T22:41:53Z | 0.006246 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_531e5857-cb6b-49fd-b4cc-43d1b7a13e7e` | 2026-12-24T22:41:53Z | 0.002069 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_ecdf2a57-32d4-4efa-87b7-6891173cd04c` | 2026-12-24T22:41:53Z | 0.000495 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_66e0dccc-bc81-4b97-a66b-f915b03ba616` | 2026-12-24T22:41:53Z | 0.000646 | SETTLED 200 |
| prism | `sarvam-prism` | `20261224_20fb5d77-9b7a-46bb-b738-707d4f9a8c50` | 2026-12-24T22:41:53Z | 0.001076 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_80200c18-0a16-4e23-97ff-40bb6beee607` | 2026-12-24T22:41:53Z | 0.001939 | SETTLED 200 |
| managed_agents | `sarvam-105b` | `2323263c6057e414fbe00f5029be6d67` | 2026-12-24T22:41:53Z | 0.042399 | SETTLED 202 |
| translate | `sarvam-translate:v1` | `20261224_d0da2604-67b1-48ee-8f46-bfcec9913ca1` | 2026-12-24T22:41:54Z | 0.042 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_6ad8549a-3a31-43d5-aa15-cacde772a223` | 2026-12-24T22:41:54Z | 0.02 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_7744df2d-574e-46a9-9a38-5c6a1a5fcab4` | 2026-12-24T22:41:54Z | 0.01435 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_82e14aee-be5b-4dac-ae7c-4207facbf706` | 2026-12-24T22:41:54Z | 0.0168 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_d869c9d3-4706-4237-9632-064a095f9e7d` | 2026-12-24T22:41:55Z | 0.022 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_6cc1b469-bfb5-46ab-97eb-2b22d9847c01` | 2026-12-24T22:41:55Z | 0.0063 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_5fffee35-ed3d-4a7b-88e8-268cd89a98fb` | 2026-12-24T22:41:56Z | 0.018 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_01c9056e-b858-4583-a750-75604690517d` | 2026-12-24T22:41:56Z | 0.001849 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_e5bcfc23-57b0-4637-86de-3e40c72add5f` | 2026-12-24T22:41:57Z | 0.0063 | SETTLED 200 |
