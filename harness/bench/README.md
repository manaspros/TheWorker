# The benchmark: is it worth keeping a search out of the conversation?

| Round | Plan, written before the run | Results | Rows |
|---|---|---|---|
| 1: `keep`, `clear`, `find`, `cut` | [PROTOCOL.md](PROTOCOL.md) | [RESULTS.md](RESULTS.md) | `results/live.jsonl` |
| 2: `keep` and the repaired `cut` | [PROTOCOL-2.md](PROTOCOL-2.md) | [RESULTS-2.md](RESULTS-2.md) | `results/round-2.jsonl` |

**The default now is `keep`, by round 2.** RESULTS.md is left as it was published. Where it names `cut` as
the default, and where it credits the cut with the gain in long sessions, round 2 replaces it.

`uv run python -m bench.run` and `uv run python -m bench.round2` run offline with a scripted model, at no
cost.
