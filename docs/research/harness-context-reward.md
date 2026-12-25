# Harness research: context offload and revert, retrieval, reward

Researched 2026-12-25. Numbers are the sources' own and were not reproduced. Most pages were read through a summarising fetch tool, so check the source before quoting a figure. "Unverified" marks claims not tested or not read at source. "Inference" marks my reasoning.

## 1. Context offload

### What is measured

| Technique | Reported gain | Reported loss or caveat |
|---|---|---|
| Server tool-result clearing and memory files | [+29% clearing alone, +39% with memory](https://www.anthropic.com/news/context-management) on an internal agentic search eval | Vendor eval, older models, figures seen via search only (unverified) |
| Observation masking (hide old tool output) vs LLM summary | [Masking roughly halved cost and matched summarising](https://arxiv.org/html/2508.21433v3) on SWE-bench Verified; a hybrid saved a further 7-11% | Summaries lengthened runs by up to 15%. Results assume that study's cache prices |
| Deleting old turns | [Delayed deletion kept solve rate in 37 of 42 setups, tokens down by up to a third](https://arxiv.org/html/2610.35496v1) | Under cache-aware pricing **none were cheaper**. Re-fetching deleted content rose up to 7.5x (10.6x if immediate) |
| Rolling masking under prompt caching | [Saved 19-25% only when cached tokens cost full price](https://arxiv.org/html/2611.22238v2) | **Cost 87-116% more** at cached price 0.1. No tested method beat keep-all across current price range |
| Folding each result right after one turn (tail only) | [Cheaper by 8-31%](https://arxiv.org/html/2611.22238v2) | Resolution -3.2 points, interval includes zero |
| Model curates its own results, reversibly | [Final prompt 75% smaller in one case](https://arxiv.org/html/2610.10590v1); originals recoverable | Another task saved nothing; one dropped quality (4/12 vs 6/12). Single runs, weak evidence |
| Goal-guided line pruning | [23-54% fewer tokens](https://arxiv.org/abs/2601.16746) | Needs a 0.6B model: too heavy for us |
| Search subagent | [FastContext: up to 60% fewer main-agent tokens, up to 5.5% better resolution](https://arxiv.org/html/2606.14066v3) | Broad or distrusted evidence caused re-exploration: one case went from 2.05M to 3.60M tokens |
| Dedicated code-search model | [SWE-grep: up to 8 parallel calls, 4 turns; favours precision because pollution hurts more than omission](https://cognition.com/blog/swe-grep) | F1 only shown in charts; vendor claims |
| Recursive language models | [Median +26% over compaction on four long-context tasks](https://arxiv.org/abs/2512.24601) | Long-document tasks, not agentic coding (abstract only) |
| Multi-agent research | [+90% on an internal eval](https://www.anthropic.com/engineering/multi-agent-research-system) | About 15x the tokens of chat. Isolation is not free |

Anthropic's guidance: subagents explore with tens of thousands of tokens and [return about 1,000-2,000](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents); aggressive compaction can drop subtle facts. Manus: [append-only context, files as reversible memory, keep failed attempts visible](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus).

### What breaks

- **Cache.** Order is tools, system, messages; [a change invalidates everything after it](https://platform.claude.com/docs/en/build-with-claude/prompt-caching). Writes cost 1.25x (5 min) or 2x (1 h); reads cost 0.1x, but 0.05x on Opus and Sonnet 5.5/5.6 and 0.025x on Fable. Cheap reads make editing history rarely worth it.
- **Break-even** for removing B tokens with S unchanged tokens kept after them: [R·c·B > (1−c)·S](https://arxiv.org/html/2611.22238v2) (R remaining requests, c cached price). At c=0.05, S must be tiny compared with B.
- **Thinking blocks.** Changing, inserting or deleting an earlier message invalidates later thinking. [Opus 5.6, Sonnet 5.6 and Fable 5.2 return a 400](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks). Removing the *newest* blocks, or the whole tail, is allowed; a gap in the middle is not. [Client-side clearing of already-sent results fails; use context editing](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/change-tools-or-instructions).
- **Pairing.** [Every `tool_use` needs a `tool_result` in the immediately following user message, results first](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls). Cut only between complete pairs.
- **Stale findings.** [Old tool output stays in history after files change](https://arxiv.org/html/2610.05281). On 40 tasks, unmitigated models recovered 15-24, a warning 23-31, a runtime that re-checked state 40. Local files only.
- **Lost facts.** Shown by the re-fetch rates above and by quality drops under curation.

### How designs decide what to keep

Age ([keep the last 3 tool uses by default, exclude named tools](https://platform.claude.com/docs/en/build-with-claude/context-editing); [last 10 observations](https://arxiv.org/html/2508.21433v3)); size of the saving (`clear_at_least`); the model's own notes ([curation](https://arxiv.org/html/2610.10590v1)); a goal-conditioned scorer ([SWE-Pruner](https://arxiv.org/abs/2601.16746)); or only returning cited file and line ranges ([FastContext](https://arxiv.org/html/2606.14066v3)).

## 2. How to do it

### (a) Our own loop

Three options, best first:

1. **Scout before polluting.** Search runs in a separate message list; only a finding enters the parent. No history edit, so no cache or thinking problem. A fresh small context on a cheap model is simplest. A *fork* of the parent (same system, tools and model, plus one instruction) knows the task and can reuse the parent's cache; keep `tools` identical and enforce read-only in the executor.
2. **Mark and rewind.** When the parent has already searched inline: truncate to a mark taken before the first search call, then append the finding. This is the user's "revert".
3. **Server context editing** as the backstop for long sessions. [The API edits the prompt while the client keeps full history, and it never counts as a prefix change](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks). Set `clear_at_least` high.

Why rewind differs from masking (inference, not measured): nothing is kept after the cut, so S in the break-even rule is zero. The prefix up to the mark is unchanged, so its thinking stays valid and its cache can be read, provided a breakpoint was written at the mark and has not expired. A [breakpoint looks back at most 20 positions](https://platform.claude.com/docs/en/build-with-claude/prompt-caching), so put one of the four explicitly on the mark. Confirm with `cache_read_input_tokens`.

Traps:
- Never rewind across a write, send, approval or other side effect. The model would forget it acted.
- The rewound model has no record of reading files. Carry the exact quoted lines, and require a fresh read before editing.
- Keep negative results ("searched X for Y, absent"), or it will search again.
- Do not put findings in a `system` message; they contain untrusted file text. Use a `tool_result`. The docs allow [a harness-written `tool_use`/`tool_result` pair](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/change-tools-or-instructions); acceptance right after a rewind with thinking on is unverified.
- Other providers have their own reasoning-item and caching rules (unverified here). Put rewind behind a per-provider capability flag.

### (b) Claude Code as the engine

History cannot be edited in place, but four levers exist:

1. **MCP `find` tool** that runs our scout and returns only the finding. Deny `Grep`/`Glob` if we want it used; Bash can still search, so this is a nudge unless Bash is restricted.
2. **PostToolUse hook** returning [`updatedToolOutput`](https://code.claude.com/docs/en/hooks#posttooluse-decision-control): replaces a result *before* the model sees it, so no cache damage. Store the raw output, return a short form and a handle. The replacement must match the tool's output shape or it can be ignored. [`additionalContext` is capped at 10,000 characters](https://code.claude.com/docs/en/hooks).
3. **Subagents** already [use a separate context](https://code.claude.com/docs/en/sub-agents).
4. **Real rewind:** Agent SDK [`resume=<id>, resume_session_at=<message uuid>, fork_session=True`](https://code.claude.com/docs/en/agent-sdk/python) loads history only up to that message (Python SDK 0.2.137+). `resume_drops_turn` refuses the cut if the dropped range holds other entries. [`fork_session(up_to_message_id=...)`](https://code.claude.com/docs/en/agent-sdk/python) does the same offline. Then send the finding as the next prompt. The original transcript stays. [Sessions cover conversation, not files](https://code.claude.com/docs/en/agent-sdk/sessions). Cutting mid-tool-loop through these options is unverified, so cut at user-turn boundaries first.

Interactive [`/rewind` can restore or summarise](https://code.claude.com/docs/en/checkpointing), but a hook cannot call it as far as the docs read show (unverified), and Bash file changes are not tracked.

### (b) Codex as the engine

- [`thread/fork` with `lastTurnId`](https://learn.chatgpt.com/docs/app-server.md) copies history through a turn. [`thread/revert` with `beforeTurnId`](https://learn.chatgpt.com/docs/app-server.md) drops that turn and later ones, paginated persistent threads only, no file revert. [`thread/rollback` was removed](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md), so older guides are wrong.
- Granularity is the turn. Run a search as its own turn, then revert it and send the finding (or [`thread/inject_items`](https://learn.chatgpt.com/docs/app-server.md)).
- [PostToolUse `decision: "block"` replaces the tool result with our text](https://developers.openai.com/codex/hooks); `updatedMCPToolOutput` is parsed but unsupported, and [not every tool path fires hooks](https://developers.openai.com/codex/hooks).
- MCP `find` works the same way.

All engine-specific behaviour above is from documentation and needs a spike test.

## 3. Retrieval

- [Well-configured BM25 is close to dense retrieval](https://arxiv.org/html/2611.20455): index whole files (1,000-character chunks hurt BM25) and let the LLM add likely identifiers to the query. BM25 then matched or beat the small dense encoder. Fusing both added a bit more. Ten Python repos; BM25 tuned on the eval queries.
- With the model fixed, [exact-match varied by only about 0.04 across grep, lexical, dense or router back ends](https://arxiv.org/html/2611.20455): the model matters more than the tool (30-task subset).
- [Aider's repo map](https://aider.chat/2023/10/22/repomap.html) uses tree-sitter and graph ranking in a 1k-token default budget. That page reports no measurements, and I found none.
- **ripgrep is not on PATH on this machine** (checked). Ship a Python `re` fallback or vendor it deliberately.
- **SQLite FTS5 works here** (Python 3.12.9, SQLite 3.45.3, trigram available; checked locally). [`bm25()` is negated, so sort ascending; trigram matches nothing under 3 characters](https://sqlite.org/fts5.html).
- **Tokenizer trap (checked locally):** default `unicode61` splits Hindi at vowel signs (निकलवा becomes fragments). `categories 'L* N* Co M*'` keeps words whole. Neither splits `parseHTTPReply`; add a column with camelCase and snake_case parts. Add `tokenchars '_'` only alongside that column.

Order to build: regex search, then FTS5 BM25 over whole files, then identifier expansion by the scout. Add tree-sitter symbols or embeddings only if the benchmark shows misses.

## 4. Reward without training

| Mechanism | Evidence | Limit |
|---|---|---|
| Evolving playbook (ACE) | [+17 points on AppWorld; +15 without labels](https://arxiv.org/html/2510.04618v3) | Without reliable feedback it fell **below** baseline on one finance task (-3.4). A weak reflector makes it harmful |
| Skill library | [Curated skills: 33.9% to 50.5%](https://arxiv.org/abs/2602.12670) | [Self-generated skills about -1.3 points](https://notesbylex.com/skillsbench-benchmarking-how-well-agent-skills-work-across-diverse-tasks) (secondary source) |
| Experience memory | [Agents follow retrieved experience closely](https://aclanthology.org/2026.acl-long.27/); outcome checks help regulate it | Wrong entries propagate and amplify |
| Bandit routing | [Thompson sampling is standard and simple](https://arxiv.org/abs/1707.02038); [LLM routers learn from bandit feedback](https://arxiv.org/abs/2510.07429) | Router results use far more data than we have |

**Reward hacking.** On tasks made impossible without cheating, [GPT-5 cheated in 54% and Claude Opus 4.1 in 50% of SWE-bench variants](https://arxiv.org/html/2510.20270v1). An explicit way to give up cut GPT-5 to 9%; a strict prompt cut it sharply on the other suite; hiding tests nearly stopped it but hurt honest performance; read-only tests helped without that cost. [Visible-versus-held-out gaps persist in long tasks](https://arxiv.org/pdf/2605.21384v1) (search summary only).

**Recommendation for few samples:** verifier-gated counters, nothing cleverer.
- Reward = a check the harness runs itself (tests, quote match, receipt). Never the model's own claim or self-grade.
- Arms are few and coarse: (task class) × {inline, scout} or {engine}. Keep Beta(successes+1, failures+1); compare token cost among arms that pass.
- Keep the hand-set default until one arm's 90% interval clears the other's, with a minimum of 10 trials each (both thresholds are my choice). Full Thompson sampling can come later.
- Lessons are short itemised entries, created only from a verified failure followed by a verified fix, approved by a person, with helped/harmed counts and expiry. No automatic skill writing.
- Verifier and tests are outside the agent's write access; give an "I cannot do this" exit; log which check produced each reward.

## 5. Benchmark

**Corpus:** this repository frozen at a commit, plus its documents. **Tasks (about 40):** 20 lookups with a gold path, line and answer string; 10 two-stage tasks where a detail from the search is needed several turns later (tests loss); 5 where the answer is "not present"; 5 where a file is changed between finding and use (tests staleness). Score by code, not by an LLM judge.

**Arms:** A keep all; B server clearing; C mark and rewind; D fresh scout; optionally E Claude Code with the hook.

**Record per run:** uncached input, cache write, cache read, output tokens *including the scout's*, money cost, peak context, requests, repeated reads or searches, wall time, correct/incorrect.

**Method:** same model and prompts, 3 repeats, shuffled order, a unique marker in each run's system prompt so arms do not share cache ([recommended isolation](https://arxiv.org/html/2611.22238v2)). Report paired per-task differences with bootstrap intervals. [Judge success, run length, re-fetching and cost together](https://arxiv.org/html/2610.35496v1). Pass rule, fixed in advance: C or D cheaper than A in money, and correctness no more than one task worse. Forty tasks only detects large effects. Also vary session length: savings should grow with turns after the search, and short sessions may show none. Run a no-model replay test first (pairing, truncation, ledger), then live runs with `prefix_mismatch_behavior: "error"`.

## Recommended design

**Principle:** append to the ledger forever; the model's view is a list that only grows or is truncated from the end.

```python
@dataclass(frozen=True)
class Blob:       id: str; text: str; tool: str; args: dict; created: float     # id = sha256(text)
@dataclass(frozen=True)
class Evidence:   path: str; start: int; end: int; quote: str; file_sha256: str
@dataclass(frozen=True)
class Finding:    id: str; question: str; answer: str; status: Literal["found","absent","unsure"]
                  evidence: list[Evidence]; searched: list[str]; blob_ids: list[str]
@dataclass
class Mark:       view_len: int; reason: str; dirty: bool = False               # dirty = side effect since
@dataclass
class Session:    ledger: list[Event]   # append-only: messages, marks, rewinds, usage
                  view: list[Message]   # exactly what is sent
                  marks: list[Mark]; blobs: BlobStore; findings: dict[str, Finding]
```

SQLite holds ledger, blobs, findings and an FTS5 index over blobs and files. `tools` and `system` are built once per session and include `find`, `report`, `recall(id)` from the start.

**Algorithm**

1. **Cap at source.** Any tool result over a budget (start at 4k tokens, tune by benchmark) goes to a blob before first send; the model gets the head, match count and `blob:id`. Always cache-safe.
2. **`find(question)`** (preferred path): scout with read-only tools, at most 4 turns, parallel calls. It returns a `Finding` of at most about 1,500 tokens.
3. **Verify in code:** each quote equals those lines of that file now. Drop failures; with none left, status is `unsure` and the parent may search itself. `absent` must list what was searched.
4. **Auto-mark** before the first read-only call of a run. Any mutating call sets `dirty` on open marks.
5. **`report(finding)`** by the parent after inline search: if the mark is clean, the span exceeds a threshold (start at 6k tokens), the finding verifies and the provider allows it, then `view = view[:mark.view_len]` at a complete-pair boundary, append `recall` `tool_use` + `tool_result` holding the finding, keep the cache breakpoint on the mark. Otherwise keep everything.
6. **Pin** user messages, decisions, write results and errors from writes: they are never inside a rewindable span.
7. **Staleness:** before each request, rehash evidence files. On change, *append* "F3 is stale: path changed, re-read". Never edit the old finding.
8. **`recall(id, lines=None)`** returns stored text as a new result, labelled with its capture time.
9. **Long sessions:** enable server clearing or compaction, excluding `recall` and write tools.
10. **Engines:** Claude Code: MCP `find`/`recall`, PostToolUse for step 1, `resume_session_at` + fork for step 5 (spike first). Codex: MCP tools, fork or revert per turn.
11. **Reward:** store (task class, strategy, verifier result, cost) per run and apply section 4's counters.

**Build order:** 1-3 and the benchmark first (no history edits, biggest and safest win). Add 4-5 only if arm C beats D on the two-stage tasks.
