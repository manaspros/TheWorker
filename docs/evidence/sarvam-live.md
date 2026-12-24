# Sarvam, live

Written by `scripts/sarvam_live.py` at 2026-12-24T19:18:31Z from the spending ledger. This run cost Rs 1.8461; the ledger stands at Rs 6.1149 of 200. People and papers are invented. Costs are worked out from the price list and the reported usage, before GST.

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
| bulbul | `bulbul:v4-flash` | `20261224_10fd5a3b-1a63-4e8e-8673-82c258dab12a` | 2026-12-24T19:18:18Z | 0.038 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_c91134eb-df1d-4d1e-9066-347faab6a4ca` | 2026-12-24T19:18:18Z | 0.002163 | SETTLED 200 |
| document_ai_extract | `sarvam-vision-v1` | `52a6d897-cb71-4281-a54d-d1da089b1cb7` | 2026-12-24T19:18:18Z | 1 | SETTLED 201 |
| document_ai_parse | `sarvam-vision-v1` | `8eef4d25-2b08-4876-971d-b3dae6fa3cbf` | 2026-12-24T19:18:18Z | 0.5 | SETTLED 201 |
| chat | `sarvam-105b` | `20261224_b95ac59a-6665-46c5-8c4b-d91ca74b5b4c` | 2026-12-24T19:18:19Z | 0.001859 | SETTLED 200 |
| saaras | `saaras:v4` | `20261224_a4f2c810-3718-479b-9d76-bd0524e86fd9` | 2026-12-24T19:18:19Z | 0.016333 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_85b26690-9352-4839-8129-5bba304751bf` | 2026-12-24T19:18:19Z | 0.001708 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_a40c38a4-8cf6-4bd0-81d4-7eba02493b62` | 2026-12-24T19:18:19Z | 0.004494 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_110e3ac2-8dbb-47c3-83a4-dfde6977ebb2` | 2026-12-24T19:18:20Z | 0.001899 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_e6ea1948-cbf7-4251-82c9-39244cc98417` | 2026-12-24T19:18:20Z | 0.02065 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_b2eb10bb-85ea-42ac-9347-0b0d7db9ed19` | 2026-12-24T19:18:20Z | 0.001687 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_1162a5a3-56bf-4ad8-b25a-17fc52f85a94` | 2026-12-24T19:18:20Z | 0.005974 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_c573508e-97c1-4270-920a-ceb7a5410f0f` | 2026-12-24T19:18:20Z | 0.00437 | SETTLED 200 |
| token_factory | `deepseekv4.1-flash-1214` | `20261224_a6cefe5a-91bf-48cc-b906-e18aa07729a5` | 2026-12-24T19:18:21Z | 0.002124 | SETTLED 200 |
| managed_agents | `sarvam-105b` | `e53af7363b3aff2a79c7bd5910932c31` | 2026-12-24T19:18:21Z | 0.086328 | SETTLED 202 |
| chat | `sarvam-105b` | `20261224_851bfa61-f591-4e92-aa0c-9eb6cb2d6ebc` | 2026-12-24T19:18:21Z | 0.000409 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_b2a3206f-bb5e-4f4c-966b-42eba588f6c6` | 2026-12-24T19:18:21Z | 0.001919 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_e2fd9b20-6224-4cc4-b61e-86cc4d75c3ff` | 2026-12-24T19:18:21Z | 0.002935 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_942dfa6f-395d-4408-bcfe-31857e48081e` | 2026-12-24T19:18:21Z | 0.000435 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_e3a20bde-134e-4e82-b69d-9eb95d2aed00` | 2026-12-24T19:18:22Z | 0.01505 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_2a55e885-9ccb-4773-a374-160d429c4e10` | 2026-12-24T19:18:22Z | 0.001563 | SETTLED 200 |
| prism | `sarvam-prism` | `20261224_c1314f95-c322-452b-933d-6df063ebd253` | 2026-12-24T19:18:22Z | 0.001076 | SETTLED 200 |
| translate | `sarvam-translate:v1` | `20261224_c52f3bf8-4db2-495f-a5b9-a1a26a6634c4` | 2026-12-24T19:18:22Z | 0.042 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_d3ff4a63-dea8-4549-927c-ad6ce9cde96f` | 2026-12-24T19:18:22Z | 0.02 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_18dd5e5b-337e-4eae-a12c-7b0c9cebfb58` | 2026-12-24T19:18:22Z | 0.000495 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_6836fb83-fdef-4ef7-83b7-fd23b8325b12` | 2026-12-24T19:18:22Z | 0.0168 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_87e25fee-0f69-4ef8-ae58-e682e3b0c876` | 2026-12-24T19:18:22Z | 0.001295 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_9c099587-d423-4c62-bfbb-7adca01d2a74` | 2026-12-24T19:18:23Z | 0.022 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_394a3919-7140-4b16-92f3-fae9d83beb06` | 2026-12-24T19:18:23Z | 0.0063 | SETTLED 200 |
| transliterate | `transliterate` | `20261224_df78944d-ffc0-42ff-b379-2943d1895cf9` | 2026-12-24T19:18:23Z | 0.018 | SETTLED 200 |
| chat | `sarvam-105b` | `20261224_f25a0a22-4c3a-462a-97c7-9c3b8db70e9d` | 2026-12-24T19:18:24Z | 0.001889 | SETTLED 200 |
| language_detection | `text-lid` | `20261224_6a62053b-7687-4a64-b081-4d344d151bae` | 2026-12-24T19:18:24Z | 0.0063 | SETTLED 200 |
