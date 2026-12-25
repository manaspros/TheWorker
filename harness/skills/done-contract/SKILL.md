---
name: done-contract
description: Write down what done means before starting a task, as checks that code or the person can run. Use at the start of work that takes more than one step.
license: MIT
metadata:
  version: "1"
---

# Write the done contract before starting

1. Restate the goal in one sentence. Name what is out of scope.
2. List the checks that would show the goal is met. Prefer, in this order:
   a command and its exit code, a file and the text it must hold, a page or API and the answer it
   must give, a question only the person can answer.
3. For each check, ask: could it pass while the goal is not met? If yes, tighten it or add one.
4. Run the checks now. A check that already passes before any work proves nothing about the work.
5. Name the files the checks depend on (tests, fixtures). Do not edit them to make a check pass.

If the task already has a done contract, work to that one. Only the person can change it; when a
check looks wrong, say so and ask.
