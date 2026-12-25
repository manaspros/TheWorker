---
name: review-a-diff
description: Review a set of changes against what they were meant to do. Use before saying that a change is finished, or when asked to review a diff.
license: MIT
metadata:
  version: "1"
---

# Review a diff

1. State what the change is meant to do, from the task or request, not from the diff.
2. Read the whole diff. List every file and why it is there. Question any file you cannot explain.
3. For each behaviour changed, find the callers and ask what now gets a different result.
4. Check the edges: empty input, missing file, failure half way, running twice.
5. Look for what is absent: a test for the new behaviour, a doc that now says something untrue.
6. Look for leftovers: debug output, commented-out code, keys or personal data, unrelated edits.
7. Run the tests or the checks. Report what you ran and what it printed.

Report findings in order of how much harm they would do, each with file and line, what happens,
and the input that shows it. If you found nothing, say what you checked.
