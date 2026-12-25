# Case study: the paperwork app as a task of the harness

The paperwork app at the root of this repository files claims with an office. Here the harness is
given "Get Asha's PF out" and stays on it until the office's signed receipt is in its folder. The
harness knows nothing about paperwork. Everything specific is in this folder.

Asha and Ravi, their papers and the office are invented. The office is simulated and cannot file
anything real. The run uses the app's offline rules, with no Sarvam calls.

## How it fits together

- `engine.py` is a command engine. Each run takes one step over the app's HTTP API: it starts the
  case if there is none, reads it, and ends with one line: `NEXT` (look again later), `ASK` (what
  you must approve or provide, and where), or `CANNOT`. When the case is done it saves the receipt.
- The done contract is one `ReceiptCheck` against the office's public key, pinned when the task is
  created.
- The office signs its `decision` object. The check verifies a file without its `signature` field.
  The engine writes the decision's fields with the office's signature beside them, so the signed
  bytes are the same and nothing is signed again.
- You approve in the paperwork app, for the exact payload. Then `person.py pin` binds the receipt to
  that payload and to the filing that carried it. Until then no receipt passes. A corrected claim is
  approved and pinned again.

## Run it

```powershell
docker compose up -d --wait          # from the repository folder
uv sync
uv sync --project harness
uv run python case-studies/paperwork/story.py
```

`story.py` plays the person and the officer against a private copy of the stack, with its own
databases and ports, and drops it afterwards. `uv run python -m pytest case-studies/paperwork` runs
the same story as a test (test HC01). It takes about five minutes, 90 seconds of it waiting for a
killed run's lease to end.

To use it by hand, start the stack, copy `config.example.toml` into the harness's `config.toml`, then,
with `harness/.venv/Scripts/python.exe` as `python`:

```powershell
python case-studies/paperwork/person.py new "Get Asha's PF out" --dir ~/asha-pf --local var/local.json
worker tick                          # or keep `worker up` open
# give papers and approve in the app, then:
python case-studies/paperwork/person.py pin TASK --citizen asha --local var/local.json
worker wake TASK
```

`worker do --receipt` can express the same check. `person.py new` stays because it reads the office's
key from `local.json` and allows many attempts without progress, which an office that takes days
needs and `worker do` has no option for.

## What the recorded run shows

[evidence/hc01-transcript.txt](evidence/hc01-transcript.txt) is the output of one real run on Windows 11.

- The harness is killed just after the app has started the case and before the engine saved its id.
  The next run finds that case. Asha has one case at the end.
- It asks for papers, then for approval. Nothing is filed before the approval.
- The app sends a reminder after the demo clock moves three days.
- Four receipts are refused: one signed with another key, Ravi's genuine accepted one, the office's
  genuine refusal, and that refusal edited to say accepted.
- The office refuses, Asha's service letter corrects the dates, she approves again, the officer
  accepts, and the task becomes `done` when the harness checks the receipt.
- The office counts three filings: Ravi's one and Asha's two, one for each approval.

## Limits

- The app has one owner token, and it can also approve. `engine.py` allows itself only `GET` on cases
  and approvals and `POST /tell`, but that is a rule in the script. The server does not enforce it,
  and a command engine runs with your account's rights. A read-only token in the app would fix this.
- The app, not the harness, sends filings and prevents duplicates. The kill test shows that the
  harness does not start a second case.
- A lost harness folder loses the pin and the case id. An open case with the same request is picked
  up again; you pin again.
- A step that finds nothing new counts against the harness's no-progress limit. The task allows 30,
  and the engine asks for a day's wait while the office has the claim.
- The demo clock moves the app and the office. The harness keeps real time, so the story uses
  `worker wake`.
- The kill test was run on Windows only.
