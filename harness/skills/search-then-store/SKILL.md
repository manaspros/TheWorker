---
name: search-then-store
description: Search a workspace to answer one question, then keep the short answer with exact quotes instead of everything that was read. Use before changing code or documents you have not read.
license: MIT
metadata:
  version: "1"
---

# Search, then store the answer

1. Write the question as one sentence that has a checkable answer.
2. Look for a stored finding that answers it. Use it only if its file has not changed.
3. Otherwise search. If a `find` tool is available, give it the question.
4. Record the answer as: the answer in one or two sentences, then for each piece of evidence the
   file path, the line numbers and the exact quote.
5. Say what you searched. "Not found in these places" is a valid answer; "does not exist" needs a
   search that would have found it.

Work from the stored answer. Read a file again only when you are about to change it or the quote is
not enough.
