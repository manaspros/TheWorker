# Sarvam AI: what each client needs, and what our key reaches

Docs read and API probed on 2026-12-24/25 (UTC times in the request IDs). Doc paths below are under
`https://docs.sarvam.ai/`; add `.md` to any of them for plain Markdown. All prices exclude GST.
Every section says what comes from the docs and what was seen live. Where the two differ, the live result is marked **Seen**.

## 1. Live results

One call per row unless noted. Content was invented. Cost is computed from the price list and the reported usage; it is not read from a bill.

| Product | Reached | Endpoint, model | HTTP | ms | Request ID | Rs |
|---|---|---|---|---|---|---|
| Saaras, transcribe | yes | `POST /speech-to-text`, `saaras:v4` | 200 | 1435 | `20261224_c36faf10-ab42-45bb-8e81-c2072c25a379` | 0.028 |
| Saaras, translate | yes | same, `mode=translate` | 200 | 1515 | `20261224_8ccd4c68-a2d0-496a-b638-644958984456` | 0.028 |
| Bulbul | yes | `POST /text-to-speech`, `bulbul:v4-flash` | 200 | 1724 | `20261224_2fd65999-6481-4839-886d-3b8e5d4dea6e` | 0.086 |
| 105B, JSON schema | yes | `POST /v2/chat/completions`, `sarvam-105b` | 200 | 2555 | `20261224_57b44eab-f9ab-4346-9886-312bc7f7201b` | 0.0014 |
| 105B, tool call | yes | same | 200 | 1225 | `20261224_432e58bf-76da-4d0e-8f3b-f544ad384ccd` | 0.0019 |
| Managed Agents, turn | yes | `POST /v1/responses` on the Managed Agents host, `sarvam-105b` | 202 | 1763 | `2a667428178a935f884d7b694b385d4e` (`x-kong-request-id`) | 0.079 |
| Prism | yes | `POST /v2/systemone`, `sarvam-prism` | 200 | 2009 | `20261224_67851665-5129-4f1a-ba09-2c2df2726269` | 0.0007 |
| Document AI, Extract | yes | `POST /doc-ai/v1/job/extract` | 201 | 2378 | `3ce26269-5e52-4cf5-9671-567640d7455a` | 1.00 |
| Document AI, Classify | yes | `POST /doc-ai/v1/job/classify` | 201 | 1452 | `541242a5-b1e9-4cda-9dca-c8b058743ea6` | 0.50 |
| Document AI, Parse | yes | `POST /doc-ai/v1/job/parse` | 201 | 1242 | `deb96727-9d0d-4e33-93c4-3a595c5c656d` | 0.50 |
| Translate | yes | `POST /translate`, `sarvam-translate:v1` | 200 | 1656 | `20261224_eddebf9e-9d18-4ce8-9cc2-ffb513e75dc1` | 0.042 |
| Transliterate | yes | `POST /transliterate` | 200 | 1762 | `20261224_215887df-1b9f-46e8-8ac7-8ec4e00f779a` | 0.032 |
| Language detection | yes | `POST /text-lid` | 200 | 2677 | `20261224_8b46360e-a0f1-41a2-805e-57413915a042` | 0.012 |
| **Voice Agents** | **no** | `POST .../outbounds` on `apps.sarvam.ai` | **401** | 1375 | `20261224_2469a1c0-1a19-4937-995c-d39ff96d9289` (a refused request, not a working call) | 0 |
| Token Factory, DeepSeek | yes | `POST /v2/chat/completions`, `deepseekv4.1-flash-1214` | 200 | 1323 | `20261224_4e2158ef-ce35-4e60-a985-c92a446062ab` | 0.0019 |
| Token Factory, Gemma | yes | same, `gemma4` | 200 | 1513 | `20261224_4658bc1d-3dd7-453a-8c50-b878f6515420` | 0.0024 |

Four more 105B calls tested reasoning and the token cap (Rs 0.006 together, section 5). **Total about Rs 2.32.**
Refused requests and free reads are counted as Rs 0. The balance and the bill were not checked; the docs show no balance endpoint, only the console.

## 2. Things that should change our design

1. **Voice Agents cannot run with this key.** It needs its own workspace key, a committed agent, a phone number and KYC, all done by a person in the console (section 12).
2. **Managed Agents carries a large hidden prompt.** A one-question, one-tool turn used **16,314 input tokens** over what were presumably two model calls, with every built-in tool off, a two-line prompt, one function and one attached skill. It cost Rs 0.079. A direct 105B tool call cost Rs 0.0019. Use the direct loop for bulk work such as the 60-case comparison.
3. **Set `reasoning_effort: "none"` explicitly to turn 105B reasoning off.** `null` leaves it on, although some doc pages say `null` or `None` turns it off.
4. **A field Extract did not find came back as `null` with confidence 1**, although the docs say 0. Test the value for `null` first. Never read confidence as "it was found".
5. **`/results` from Document AI contains a presigned link to the uploaded file**, valid for about an hour without a key. Strip `documents[].source_file` before logging or storing results.
6. **Request IDs are in three places** (section 3). The Managed Agents host does not send the `x-request-id` header its docs promise.
7. **Deploying a managed agent changed its scope from `user` to `workspace`.** Do not put a person's details in instructions or skills. Managed Agents bodies also contain `createdByName`, the account owner's real name: do not log or publish raw bodies.
8. **A function call can wait at most 50 minutes** (`function_timeout_seconds` 10 to 3000). Approvals and office waits must stay in our Postgres, not inside a managed turn.
9. **`transcribe` turned the spoken "तीन" into "3".** Use `mode=verbatim` if exact words matter.
10. **Introductory prices for 105B and DeepSeek V4.1 Flash are documented only through the end of 2026.** Read prices from config and check them again in January.
11. **The free signup credit is Rs 100, below our Rs 200 cap.** A 402 can arrive before our ledger refuses anything. The balance is shared by the whole organisation.
12. **Data is kept indefinitely by default** until an organisation owner sets a period in Settings → Workspace → Data policy. Document AI has no override there; its docs say 8 days, and the live `capabilities` body agrees (`retention_seconds` 691200).

## 3. Shared rules

| Host | Used for | Auth |
|---|---|---|
| `https://api.sarvam.ai` | speech, text, chat, Prism, Document AI | `api-subscription-key: <key>`. `Authorization: Bearer <key>` is also documented for speech, text and chat, but **not** Document AI |
| `https://chat.sarvamclaw.sarvam.ai` | Managed Agents | `Authorization: Bearer <key>` and `X-Panja-Origin: managed_agents`. `api-subscription-key` alone gave 401 |
| `https://apps.sarvam.ai/api/...` | Voice Agents | `X-API-Key: <workspace key>`, a different key |

**Where the request ID is**

| Family | Success | Error |
|---|---|---|
| Speech, translate, transliterate, language detection | body `request_id` and header `x-request-id` (same value) | body `error.request_id` and header |
| Chat | body `id` and header `x-request-id` (same value) | body `error.request_id` and header |
| Prism | **header `x-request-id` only** | body `error.request_id` and header |
| Document AI | header `x-request-id` only, a plain UUID. The body has `job_id` and `run_id` | body `request_id` and header |
| Managed Agents | header **`x-kong-request-id`** (32 hex characters). No `x-request-id` in any of our responses | same header; the body has no ID |
| Voice Agents | header `x-request-id` (seen on 401s only) | same |

Rule for the clients: read header `x-request-id`, then `x-kong-request-id`, then body `request_id` or `id`. Store which one it was.

**Errors on `api.sarvam.ai`, except Document AI:** `{"error":{"message","code","request_id"}}`, and `param` on Prism.

| Status | Code | Do |
|---|---|---|
| 400 | `invalid_request_error` | fix; do not retry. Speech to text uses 400 for validation |
| 402 | `insufficient_quota_error` | stop: no credits |
| 403 | `invalid_api_key_error` | stop. Speech, text and chat use 403, not 401 |
| 404 | `not_found_error` | unknown model |
| 422 | `unprocessable_entity_error` | fix |
| 429 | `rate_limit_exceeded_error`, `model_rate_limit_exceeded_error`, `audio_duration_busy_error` | back off |
| 429 | `seat_budget_exhausted_error` | do not retry |
| 500, 502, 503 | `internal_server_error` and others | back off |

Seen: `/translate` with a bad language gave 400, id `20261224_2adcad30-ec14-4b26-987a-3a6b7a150ae0`; chat with an unknown model gave 404 `Model 'no-such-model' not found.`

**Pay-as-you-go rate limits, per minute:** speech to text REST 150, batch 20; text to speech 150; translate, transliterate and language detection 60; 105B 60; other chat models 50; Prism 120; Document AI Parse 200, Extract 30, Split 60, Classify 100. No `X-RateLimit-*` headers are documented on `api.sarvam.ai`. The Managed Agents host sends them (3000 a minute seen).

Docs: `api-reference/authentication`, `api/getting-started/errors-troubleshooting`, `api/getting-started/rate-limits`, `api/getting-started/pricing`, `api/getting-started/deprecations`, `api/platform/billing`, `api/platform/data-retention`.

## 4. Saaras (speech to text)

`POST https://api.sarvam.ai/speech-to-text`, multipart form.

| Field | Value |
|---|---|
| `file` | required |
| `model` | `saaras:v4`. `saaras:v3` is legacy, v2.5 is deprecated |
| `mode` | `transcribe`, `translate` (any language to English), `verbatim`, `translit`, `codemix` |
| `language_code` | `hi-IN`, `en-IN`, 21 other Indian languages, or `unknown` to detect. Odia is `od-IN` here and `or-IN` on realtime |
| `timestamp_granularity` | `word` (v4, not with `translate`) or `segment` |
| `keyterms` | one form field holding a JSON array, up to 50 terms of 64 characters, v4 only |
| `input_audio_codec` | only for raw PCM: `pcm_s16le`, 16 kHz mono |

```bash
curl https://api.sarvam.ai/speech-to-text -H "api-subscription-key: $SARVAM_API_KEY" \
  -F file=@a.wav -F model=saaras:v4 -F mode=transcribe -F language_code=hi-IN
```
Seen, `transcribe`: `{"request_id":"...","transcript":"नमस्ते, मेरी पेंशन 3 महीने से नहीं आई है।","language_code":"hi-IN"}`
Seen, `translate` with `unknown`: `{"request_id":"...","transcript":"Hello, my pension has not arrived for three months.","language_code":"hi-IN","language_probability":1.0}`

`language_probability` appears only when the language was detected. `words` or `segments` (`[{text,start,end}]`) appear when asked for.

- **Limits:** 30 seconds per REST call, else 400. WAV, MP3, AAC, AIFF, OGG/OPUS, FLAC, MP4/M4A, AMR, WMA, WebM, PCM. 16 kHz mono is best.
- **Longer audio:** batch job, up to 2 hours a file and 20 files. `POST /speech-to-text/job/v1` → `POST .../upload-files` → PUT to a presigned storage URL → `POST .../{job_id}/start` → `GET .../{job_id}/status` every 5 s or slower → `POST .../download-files`. Not probed, because it needs a storage host.
- **Price:** Rs 0.49 a minute, billed per second. Batch with speaker labels Rs 0.59.
- **Docs:** `api-reference/speech-to-text/transcribe`, `api/api-guides-tutorials/speech-to-text/rest-api`, `.../batch-api`, `.../realtime-streaming`

## 5. Sarvam 105B (chat)

`POST https://api.sarvam.ai/v2/chat/completions`, OpenAI-shaped. `/v1/chat/completions` is legacy. Model `sarvam-105b` (128K context). `sarvam-105b-conversations` has 32K and never reasons.

| Field | Notes |
|---|---|
| `messages` | roles `system`, `developer`, `user`, `assistant`, `tool` |
| `max_tokens` | always set it. Documented cap by plan: Starter 4096, Pro 16384, Business 128000. Seen: 4097 was accepted, so do not rely on the server to refuse |
| `reasoning_effort` | `none`, `low`, `medium`, `high`, `max` |
| `response_format` | `{"type":"json_schema","json_schema":{"name","strict":true,"schema"}}` or `{"type":"json_object"}` |
| `tools`, `tool_choice` | functions; `auto`, `none`, `required` or a named one. `parallel_tool_calls:false` limits to one call |
| others | `temperature` 0 to 2, `top_p`, `stop` (up to 4), `seed`, `stream`, `logprobs`; `n` must be 1 |

**Reasoning, seen:**

| `reasoning_effort` | `response_format` | Reasoning tokens | Request ID |
|---|---|---|---|
| `"none"` | JSON schema | 0 | `20261224_57b44eab-f9ab-4346-9886-312bc7f7201b` |
| omitted | JSON schema | 0 | `20261224_456a0d63-604a-47a6-9076-7938530b9ba4` |
| omitted | none | 71 | `20261224_98285a7a-d178-4430-823e-12071af631f9` |
| `null` | none | 126 (to say "OK") | `20261224_83bf44bd-b325-4cbf-aaf0-cf579feb896f` |
| `"none"` | none, `max_tokens` 4097 | 0 | `20261224_4648c688-16a8-4cfa-b4f9-058acfdfae5f` |

Each row is one call. The docs disagree on the default (`low` on the model page, `medium` on the how-to page). Reasoning is billed as output and uses up `max_tokens`: a small cap can end with `finish_reason:"length"` and empty `content`.

```json
{"model":"sarvam-105b","max_tokens":200,"reasoning_effort":"none",
 "messages":[{"role":"user","content":"Extract. Letter: ..."}],
 "response_format":{"type":"json_schema","json_schema":{"name":"refusal","strict":true,
  "schema":{"type":"object","properties":{"office":{"type":"string"},"days":{"type":"integer"}},
            "required":["office","days"],"additionalProperties":false}}}}
```
Response, trimmed:
```json
{"id":"20261224_...","model":"sarvam-105b","object":"chat.completion",
 "choices":[{"index":0,"finish_reason":"stop","message":{"role":"assistant","refusal":null,"content":"{\n  \"office\": ..."}}],
 "usage":{"prompt_tokens":43,"completion_tokens":40,"total_tokens":83,
  "prompt_tokens_details":{"cached_tokens":0},"completion_tokens_details":{"reasoning_tokens":0}}}
```
- `content` is a JSON **string**, sometimes pretty-printed. When reasoning ran, plain text began with a newline: strip it. The reasoning text is in `message.reasoning_content`.
- Tool call: `content` is `null`, `finish_reason` is `tool_calls`, and `tool_calls[0]` is `{"id":"call-...","type":"function","function":{"name","arguments":"<JSON string>"}}`. Answer with `{"role":"tool","tool_call_id":"...","content":"..."}`.
- **Price per million tokens:** Rs 10 in, 0.25 cached, 25 out. Introductory, documented through the end of 2026.
- **Docs:** `api-reference/chat/chat-completions-v2`, `api/token-factory/chat-completions`, `api/token-factory/models/sarvam-105b`, `api/token-factory/how-to/adjust-the-models-thinking-level`

## 6. Bulbul (text to speech)

`POST https://api.sarvam.ai/text-to-speech`, JSON.

| Field | Value |
|---|---|
| `text` | 1 to 2,500 characters. Write Hindi in Devanagari |
| `model` | set `bulbul:v4-flash`. If left out, the API uses `bulbul:v3` |
| `speaker` | must belong to the model, else 400. Used here: `aparna_hi_customer`. Default for v4 `shubh_enhi_ads`. For mixed Hindi and English: `simran_enhi_customer` |
| `language_code` | bn, en, gu, hi, kn, ml, mr, od, pa, ta, te, each with `-IN` |
| `speech_sample_rate` | 8000 to 48000, default 22050 |
| `output_audio_codec` | `wav` (default), `mp3`, `linear16`, `mulaw`, `alaw`, `opus` (not at 22050), `flac`, `aac` |
| `pace`, `pitch`, `loudness`, `temperature` | 0.5 to 2.0, -0.5 to 0.5, 0.1 to 2.5, 0.01 to 1.0 |

Response: `{"request_id":"...","audios":["<base64>"]}`. Decode each string. Seen: 44 characters gave a 3.44 s, 16 kHz WAV with a RIFF header; Saaras then read it back correctly.

- **Streaming:** `POST /text-to-speech/stream` returns raw audio, up to 3,500 characters, MP3 by default. WebSocket: `wss://api.sarvam.ai/text-to-speech/ws`. Neither was probed.
- **Price per 1,000 characters:** Rs 2.00 (v4-flash), Rs 3.00 (v3).
- **Docs:** `api-reference/text-to-speech/convert`, `.../convert-stream`, `.../stream`, `api/api-guides-tutorials/text-to-speech/voices`

## 7. Prism (sorting refusal letters)

The docs do cover it: `sarvam-prism` is the text model of the Decisions API. It returns probabilities, not text.

`POST https://api.sarvam.ai/v2/systemone`

```json
{"model":"sarvam-prism",
 "state":"Your application ... is returned herewith. The life certificate enclosed is not signed ...",
 "questions":{
  "refusal_type":{"type":"choice","instructions":"What kind of reply is this office letter?",
   "criteria":{"missing_document":"A document is missing, unsigned or defective and must be resubmitted",
               "not_eligible":"The office says the person does not qualify",
               "wrong_office":"The office says another office must handle it",
               "not_a_refusal":"The request was accepted or is only acknowledged"}},
  "has_deadline":{"type":"noul","instructions":"Does the letter state a deadline?"}}}
```
Seen:
```json
{"model":"sarvam-prism","answers":{
  "refusal_type":{"type":"choice","choice":"missing_document","confidence":0.9533,
    "probabilities":{"missing_document":0.9650,"not_eligible":0.0130,"wrong_office":0.0114,"not_a_refusal":0.0106}},
  "has_deadline":{"type":"noul","noul":0.9659}},
 "usage":{"input_tokens":168,"output_tokens":0}}
```
- Question types: `noul` (a yes/no probability; the word is the API's own), `choice` (2 to 255 options), `score` (2 to 10 levels). `state` is a string, object or array.
- Use `probabilities[choice]` for a threshold, not `confidence`. The docs report that at 0.9 only about 38.4% of Indian-language answers pass, against 68.5% for English. For Hindi letters, plan on more "unsure" results, or translate first and measure both.
- 32,768 tokens per question. Longer input is refused with 422, never cut. Timeout 60 s (503).
- `temperature`, `max_tokens`, `stream` and unknown keys give 422. Seen with `temperature`: `"param":"temperature"`, id `20261224_d0300f8b-bdfc-4e3f-804c-f97af2177257`. Its message mentions `/v1/decisions`, which we did not find documented; ignore it.
- **Price:** Rs 4 per million input tokens, output free. `clef` does the same with images, Rs 20.
- **Docs:** `api/token-factory/decisions-api`, `api-reference/decisions/systemone`, `api/token-factory/models/sarvam-prism`

## 8. Document AI (passbooks, letters, notices)

Submit, poll, read. The file goes straight into the multipart body (up to about 100 MiB); no presigned upload is needed.

| Step | Call |
|---|---|
| Submit | `POST /doc-ai/v1/job/{extract,classify,parse,split}` → 201 with `job_id`, `status`, `run_id` |
| Poll | `GET /doc-ai/v1/job/{job_id}/status` |
| Read | `GET /doc-ai/v1/job/{job_id}/results`. 409 `RESULTS_NOT_READY` until finished |
| Optional | `GET .../{job_id}/download-url` (Parse and Extract), `GET /doc-ai/v1/capabilities` (free) |

Stop polling on `completed`, `partially_completed`, `failed`, `rejected` or `cancelled`. Submissions accept an `Idempotency-Key` header. Seen: each one-page job was finished by its first status check, 1 to 5 seconds after the last submission.

**Extract** form fields: `file`; `schema`, a JSON **string** with an object at the root; `mode` `basic` or `advanced`; `language` such as `hi-IN`; `output_format` `json`, `csv` or `xlsx`; `instructions` up to 8,000 characters. `config_id` can replace `schema`.
```python
httpx.post(
    BASE + "/doc-ai/v1/job/extract",
    headers={"api-subscription-key": key},
    files={"file": ("passbook.png", data, "image/png")},
    data={
        "schema": json.dumps(schema),
        "mode": "basic",
        "language": "en-IN",
        "output_format": "json",
    },
)
```
Seen on an invented passbook, trimmed:
```json
{"job_id":"...","type":"extract","status":"completed",
 "result":{"account_holder":"Test Holder One","account_number":"000011112222","ifsc":"SMPL0001234",
           "last_pension_credit_date":"2026-10-01","closing_balance":18179,"nominee":null},
 "annotations":{"account_holder":{"confidence":0.9837,"sources":[{"page_num":1,"filename":"passbook.png","bbox_norm":[0.245,0.19,0.421,0.212]}]},
                "nominee":{"confidence":1,"sources":[]}}}
```
All five printed values were right, including the date picked from three rows. `nominee` was not on the page: `null`, no sources, confidence **1**.

**Classify** form fields: `file`; `request`, a JSON string: `{"config":{"categories":[{"type","description"}]}}`, up to 20 categories. Seen: `result.type` `refusal_or_return`, `classification_status` `matched` (or `unknown`, `mixed`), `confidence` 1, `reasoning`, `review_required` false. The `reasoning` is model text: show it, never act on it.

**Parse** form fields: `file`; `language` (a field named `language_code` is silently ignored); `output_format` `html`, `md` or `json` (`markdown` gives 400); `content_type` `printed`, `handwritten` or `mixed`. Results: `documents[].pages[].blocks[]` with `block_id`, `text`, `layout_tag`, `reading_order`, `coordinates`, `bbox_norm`. Seen: `type` is `digitise`, and `/results` gave blocks although `md` was asked for; per the docs, the Markdown file is behind `download-url`.

- **Files:** the guide lists PDF, PNG, JPEG, TIFF, DOCX and flat ZIPs of images, and says GIF is refused. The live `capabilities` body lists more (HEIC, WebP, GIF, HTML and others), but it covers only Split and Classify. Convert phone photos to JPEG.
- **Pages per request:** Parse 20, Classify 20, Extract 500, Split 500. Kept 8 days.
- **Not tested:** Hindi print, handwriting, real scans. Our pages were clean English images.
- **Errors are flat:** `{"title","status","detail","code","error":true,"message","request_id","retryable"}`. Seen with no schema: 400 `SCHEMA_OR_CONFIG_ID_REQUIRED`, id `8369848f-d9cd-49c7-8236-c46b9ffaefac`. A bad key gives 401 here, not 403.
- **Price per page:** Parse Rs 0.50, Classify Rs 0.50, Split Rs 0.75, Extract Rs 1.00 basic or Rs 2.50 advanced.
- For letters, the cheaper path is Parse (Rs 0.50) and then Prism on the text (under Rs 0.01), which also gives probabilities.
- **Docs:** `api-reference/doc-ai/job/{parse,extract,classify,status,results,download-url}`, `doc-ai/api/document-intelligence/languages-formats-limits`, `doc-ai/extract/configuration`, `doc-ai/resources/pricing`. `/doc-digitization/job/v1` is deprecated.

## 9. Translate, Transliterate, Language detection

All are JSON `POST`s on `https://api.sarvam.ai`.

**Translate:** `POST /translate`
```json
{"input":"मेरी पेंशन रुक गई है।","source_language_code":"hi-IN","target_language_code":"en-IN","model":"sarvam-translate:v1"}
```
Seen: `{"request_id":"...","translated_text":"My pension has been stopped.","source_language_code":"hi-IN"}`
- `sarvam-translate:v1`: 2,000 characters, 23 languages, `mode` `formal` only, no `auto` source.
- `mayura:v1`: 1,000 characters, 11 languages, source may be `auto`, `mode` `formal`, `modern-colloquial`, `classic-colloquial` or `code-mixed`, and `output_script`.
- Rs 2.00 per 1,000 characters. Docs: `api-reference/text/translate-text`

**Transliterate:** `POST /transliterate`
```json
{"input":"जीवन प्रमाण पत्र","source_language_code":"hi-IN","target_language_code":"en-IN"}
```
Seen: `{"request_id":"...","transliterated_text":"Jeevan Pramaan Patra","source_language_code":"hi-IN"}`
- 1,000 characters, 11 languages, Indian language to or from English only, source may be `auto`. No `model` field.
- One spelling comes back, and it may not be the one on a paper ("Pramaan" against "Praman"). A mismatch is a doubt, not proof of a different name.
- Rs 2.00 per 1,000 characters. Docs: `api-reference/text/transliterate-text`, `api/api-guides-tutorials/text-processing/overview`

**Language detection:** `POST /text-lid` with `{"input":"..."}`, 1,000 characters.
Seen: `{"request_id":"...","language_code":"hi-IN","script_code":"Deva"}`. Both codes can be `null`.
- Rs 0.35 per 1,000 characters. Docs: `api-reference/text/identify-language`

## 10. Managed Agents

Base `https://chat.sarvamclaw.sarvam.ai`. Send both headers from section 3. The whole flow below ran live with `sarvam-105b`; the agent, skill and session were then deleted, and the agent list was empty afterwards.

| # | Call | Seen | `x-kong-request-id` |
|---|---|---|---|
| 1 | `POST /v2/agents` | 201, `id` | `26ee7a728e200f33d95408050970435f` |
| 2 | `POST /v2/skills` `{name,description,body}` | 201, `id` | `29936b0ab30856314c8fd81a9340e24b` |
| 3 | `POST /v1/agents/{aid}/skills/{sid}` | 204 | `68932b59ecf6d978a918600a31ee5e2d` |
| 4 | `POST /v2/agents/{aid}/versions` `{"note"}` | 201, `version` 1 | `68dbe962623f1e3a9463a108db799401` |
| 5 | `POST /v2/agents/{aid}/deploy` `{}` | 200, `versionState` `live` | `5d2260382afcf718e9acce3bfc197239` |
| 6 | `POST /v1/conversations` `{agentId,title}` | 201, `id` | `77c21f6382cf5d03a860380985eae63f` |
| 7 | `POST /v1/responses` | 202, `responseId` | `2a667428178a935f884d7b694b385d4e` |
| 8 | `GET /v1/conversations/{cid}/responses/{rid}/status` | 200, `requires_action` | `7dc62f24cf64a57cfd2bf413939c633b` |
| 9 | `POST /v1/conversations/{cid}/tool-results` | 202 | `f13e3a11f7c514497164411fad15e517` |
| 10 | `GET .../responses/{rid}` | 200, the answer | `0e730e45781ab168a11ef3341cda8a6f` |

Body for 1. Every built-in tool is on by default, so list all seven:
```json
{"name":"paperwork","instructions":"...",
 "settings":{"version":1,"model":"sarvam-105b","reasoning":"none","max_output_tokens":300,
  "limits":{"max_turns":4,"max_tool_calls_per_turn":3,"max_tokens_per_turn":20000},
  "builtin_tools":{"web_search":false,"clarify":false,"sandbox":false,"code_mode":false,"todo":false,"schedules":false,"subagents":false},
  "functions":[{"name":"get_case","description":"Fetch a case by its number",
    "parameters":{"type":"object","properties":{"case_id":{"type":"string"}},"required":["case_id"]}}],
  "function_timeout_seconds":60}}
```
Body for 7 (`stream` is true unless you say false; repeating a `message.id` returns the same turn with `duplicate:true`):
```json
{"id":"<conversation id>","agentId":"<agent id>","stream":false,
 "message":{"id":"<uuid>","role":"user","parts":[{"type":"text","text":"What is the status of case C-12?"}]}}
```
Seen for 8 (`arguments` is an object here, not a string as in chat):
```json
{"status":"requires_action","requiredActions":[{"type":"function_call","requestId":"cb64...","toolCallId":"call-17ed...",
  "name":"get_case","arguments":{"case_id":"C-12"},"expiresAt":"2026-12-24T18:54:51.377878Z"}]}
```
Body for 9, with header `Idempotency-Key: <requestId>`. Answer all calls of one request together:
```json
{"requestId":"cb64...","stream":false,"results":[{"toolCallId":"call-17ed...","output":"{\"status\":\"returned\"}","isError":false}]}
```
The answer in 10 is the `text` part of the last `assistant` item in `output[]`. `usage` has `inputTokens`, `cachedInputTokens`, `outputTokens`.

- **Status values:** `in_progress`, `requires_action`, `completed`, `failed`, `stopped`. The agent can ask for functions more than once.
- **Models listed for this key:** `deepseekv4.1-flash`, `-1017`, `-1214`, `gemma4`, `glm5.3`, `sarvam-105b`. The default is `deepseekv4.1-flash-1017`, so name 105B explicitly.
- **Structured output (`settings.output_schema`):** the live list says `supportsStructuredOutput: false` for `sarvam-105b` and `-1214`, and true for the others. We did not test it. For checked JSON from 105B, use the direct chat API.
- **Skills:** attached, versioned and deployed without error. We did **not** confirm that the model read the skill. Changing a skill needs an accepted update, a new version and a deploy.
- **Limits:** 32 functions, 16 KB of parameters each, 64 KB together; one running turn per session; 105B output 16,384 tokens. A new message while a function waits gives 409 `function_call_pending`.
- **Errors:** `{"error":{"code","message","statusCode","details"}}`. Seen: 401 `CHAT_UNAUTHORIZED` "Missing or invalid bearer token"; 404 `CHAT_NOT_FOUND`. Also documented: 409 `CHAT_CONFLICT` with `details[0].reason` such as `AGENT_NOT_DEPLOYED`, 429 `CHAT_RATE_LIMIT`, `CHAT_BALANCE_EXHAUSTED`. Field errors are 422 with a `detail` list.
- **Price:** we found no price list for Managed Agents. The docs say only that session cost is worked out from each model's price. The Rs 0.079 above assumes 105B token prices. `GET /v1/agents/{aid}/conversations/{cid}/summary`, read right after the turn, had `usage: null` and `billing.status: "unavailable"`; the docs say it can lag by a minute or two. Take cost from the turn's own `usage`.
- **Webhooks** need public HTTPS on port 443, so poll on a laptop.
- **Clean up:** `DELETE /v1/conversations/{id}`, `DELETE /v2/agents/{id}`, `DELETE /v2/skills/{id}`; each gave 204.
- **SDK:** `sarvam-managed-agents`, separate from `sarvamai`. Not used here.
- **Docs:** `managed-agents/quickstart`, `managed-agents/authentication`, `managed-agents/features/{agents-and-models,models,function-tools,skills,send-messages,sessions-and-history,structured-outputs,versions-and-deploy}`, `managed-agents/production/{limits,errors-and-retries}`

## 11. Token Factory (test users)

Same endpoint, key and shape as section 5. `GET https://api.sarvam.ai/v2/models` lists the models and answered without a key.

**Use `deepseekv4.1-flash-1214` with `reasoning_effort:"none"`.** It reasons at `high` by default. Seen: `"मुझे बस थोड़ी सी मदद चाहिए, बेटा।"`, 25 output tokens. Backup: `gemma4`, which does not reason by default; its docs say it is not specifically tuned for Indian languages. Both stayed in the clerk role in Hindi, on one reply each.

| Model | Rs per million: in / cached / out | Reasoning |
|---|---|---|
| `deepseekv4.1-flash-1214`, `-1017` | 14 / 0.25 / 55 (introductory, through 2026) | `"none"` turns it off |
| `glm5.3-flash` | 13.5 / 2.5 / 45 | always on |
| `gemma4` | 35 / 10 / 90 | off by default |
| `qwen38-27b` | 18 / 5 / 230 | JSON needs `"none"`; role `developer` gives 400 |
| `glm5.3` | 126 / 20 / 390 | always on |
| `deepseekv4-pro`, `kimi-k3.1-pro` | 115 / 4 / 350, 200 / 20 / 950 | need access per organisation |

Docs: `api/token-factory/models`, `api/token-factory/chat-completions`, `api-reference/chat/models-v2`

## 12. Voice Agents: not reachable yet

**What was tried** (no call was placed; org and workspace IDs were all zeros, and the outbound body was `{}`):

| Request on `https://apps.sarvam.ai/api` | Result | Request ID |
|---|---|---|
| `POST /outbounds/v1/orgs/{o}/workspaces/{w}/outbounds`, our key in `X-API-Key` | 401 `Invalid API key format.` | `20261224_2469a1c0-1a19-4937-995c-d39ff96d9289` |
| `GET /app-authoring/v1/orgs/{o}/workspaces/{w}/deployments`, same | 401 `Invalid API key format.` | `20261224_18dd5eaf-4e35-4d5d-8797-c2e728b30108` |
| `GET /scheduling/v1/orgs/{o}/workspaces/{w}/campaigns`, same | 401 `Invalid API key format.` | `20261224_ae8ee566-0e13-44a4-ad8c-f063d2da9ad5` |
| `GET` deployments, no key | 401 `Provide a Bearer token or X-API-Key header` | `20261224_b27dca30-6ce4-46b3-9654-4a776d4c02ec` |
| `GET` deployments, our key as Bearer | 401 `Invalid Bearer token` | `20261224_e9d7ae17-7eaa-40e0-b24e-c36eb7d4fa2b` |

Full body: `{"error":{"message":"(401) Unauthorized","type":"unauthorized","code":401,"data":{"details":"Invalid API key format."}}}`

So the model API key is the wrong kind of key. These IDs belong to refused requests and must not be listed as working calls.

**What a person must do in the console, in order**
1. Sign in at `https://indus.sarvam.ai/samvaad` and create a key under **Settings → API Key**. Keep it as a separate secret.
2. Copy `org_id` and `workspace_id` from the dashboard URL or Settings.
3. Create an agent under **Build**, set prompt, Hindi and voice, and commit a version. That gives `app_id` (agent menu → Copy agent ID) and `app_version`.
4. Get a number under **Deploy → Phone Numbers → Add Connection**. Either rent from Sarvam, which needs **approved KYC** (Individual or Corporate) first, or connect an existing Exotel, Twilio, Plivo, Vobiz, Smartflo, Pulse, Intalk or SIP account. That gives `connection_id` and `agent_phone_number`. The docs do not say how long KYC takes.
5. Have enough credit for the number and the call.

**The call, once that exists** (from the docs, not run):
```
POST https://apps.sarvam.ai/api/outbounds/v1/orgs/{org_id}/workspaces/{workspace_id}/outbounds
X-API-Key: <workspace key>
```
```json
{"app_config":{"app_id":"...","app_version":1,
   "connection_config":{"connection_id":"...","agent_phone_number":"+91..."},
   "agent_variables":{"case_no":"C-12"},"app_overrides":{"initial_language_name":"Hindi"}},
 "user_config":{"user_phone_number":"+91..."},
 "webhook_config":{"url":"https://...","metadata":{"case_id":"C-12"}}}
```
- 200 returns `{"attempt_id"}`. 422 returns a `detail` list. **No idempotency key is documented**, so after a timeout do not send again: a repeat may ring the person twice.
- The result comes by webhook: `attempt_id`, `status` (`connected`, `no_answer`, `busy`, `failed`), `duration`, `interaction_id`, `failure_reason`, `final_agent_variables`, `interaction_transcript` (English text). That page describes no signature, so treat the webhook as a hint and confirm by reading `GET /analytics/v1/{org_id}/{workspace_id}/{app_id}/attempts`.
- Transcript in the spoken language: `GET /analytics/v1/{org_id}/{workspace_id}/{app_id}/transcripts/{interaction_id}`.
- **Price:** Rs 3.50 for each started minute, plus Rs 0.20 for each started 30 s on a Sarvam number, plus Rs 59 per number for 30 days, which **renews by itself**. A first call of up to a minute on a rented number is about Rs 63, near a third of our budget. Unanswered calls are free; voicemail is charged.
- **Limits on pay as you go:** 4 calls at once, 20 started a minute.
- Consent and do-not-disturb rules are the caller's responsibility. The console's DND list is documented for campaigns; the page does not say it covers instant outbound calls, so our own consent check must stand alone.
- **Docs:** `api-reference/conversations`, `api-reference/instant-outbound/create`, `api-reference/instant-outbound/webhook-payload`, `api-reference/analytics/transcripts`, `voice-agents/settings/api-key`, `voice-agents/deploy/telephony/rent-from-sarvam`, `voice-agents/deploy/telephony/bring-your-own`, `voice-agents/deploy/campaigns/dnd`, `voice-agents/pricing`

## To unblock Voice Agents

The client and its consent gate are written and tested offline (`src/theworker/sarvam/voice_agents.py`). No call has ever been placed. The account owner has to do these steps by hand, in this order:

1. Sign in at `https://indus.sarvam.ai/samvaad`. Under **Settings → API Key**, create a key. This is not the model API key, which gets a 401 here.
2. Copy the organisation ID and the workspace ID from the dashboard URL or from Settings.
3. Under **Build**, create an agent that speaks Hindi. It must say that it is an automated call, and it may use only the variables `case_id` and `respond_by`. Commit a version. Copy the agent ID and the version number.
4. Under **Deploy → Phone Numbers → Add Connection**, rent a number, which needs approved KYC, or connect one you already have. Copy the connection ID and the number.
5. Add credit. A first call of up to a minute on a rented number is about Rs 63: Rs 59 for the number, which **renews every 30 days by itself**, Rs 3.50 for the minute and Rs 0.20 for each 30 seconds.
6. Put the values in `.env`:

   ```
   VOICE_AGENTS_API_KEY=
   VOICE_AGENTS_ORG_ID=
   VOICE_AGENTS_WORKSPACE_ID=
   VOICE_AGENTS_APP_ID=
   VOICE_AGENTS_APP_VERSION=
   VOICE_AGENTS_CONNECTION_ID=
   VOICE_AGENTS_NUMBER=
   TW_VOICE_CALLS=true
   ```

7. Store a consent, with an end date, for the one number to be called. Without it the client refuses before it sends anything (I04).

Calls stay off until all eight values are set. The live script never places a call, even then: the first one is for the owner to start.

## 13. Costs to reserve in the ledger

| Call | Reserve |
|---|---|
| Speech to text | Rs 0.49 × seconds / 60 |
| Text to speech, translate, transliterate | Rs 2.00 × characters / 1000 |
| Language detection | Rs 0.35 × characters / 1000 |
| 105B | (10 × prompt tokens + 25 × `max_tokens`) / 1,000,000 |
| DeepSeek 1214 | (14 × prompt tokens + 55 × `max_tokens`) / 1,000,000 |
| Prism | Rs 4 × tokens / 1,000,000 |
| Document AI | pages × the price in section 8 |
| Managed Agents turn | at least Rs 0.10 for each model step. Our estimate, from about 8,000 input tokens a step |

Prices exclude GST. If the Rs 200 cap must include tax, add it (the docs do not state the rate).
