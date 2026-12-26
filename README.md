# TheWorker

TheWorker gives a job to an agent and keeps going until a check you chose has passed. It runs on your
computer, from the `worker` command or a web chat, with Claude Code, Codex, a model of your own or any
command as the engine.

## Install and run a first task

You need [uv](https://docs.astral.sh/uv/) and a copy of this repository. The package is not
published, so you install it from the checkout.

```powershell
uv tool install ./harness   # from the repository folder
worker init                 # writes config.toml, adds starter skills
worker demo                 # a scripted story: no key, no network
worker engines              # what can do real work here
worker do "make the tests pass" --check "python -m pytest -q" --protect "tests/*" --write
```

The last line runs in your project folder. It needs an engine: Claude Code or Codex, installed and
signed in, or one you [set up yourself](harness/docs/GUIDE.md#engines-and-models). If `worker` is not
found, run `uv tool update-shell` and open a new terminal.

## What makes it different

- Nothing is done without proof. A task is done when its checks pass. An agent saying "done" only
  makes the checks run.
- Nothing unfinished is without a next time. Every waiting task has a stored time when it is looked
  at again, or when you are reminded. Something has to be running for that to happen: `worker up`,
  or `worker autostart on`.
- One place for Claude Code, Codex, your own model and any command. The same checks judge all of
  them.
- Skills with a record on your machine. You approve the exact bytes of a skill, and the counts of
  tasks that passed or failed with it are kept here.
- A web chat. Talk something through, then make it a task.
- Bots that a team can share. Give a bot services (MCP) and skills on its page, by name or by pasting
  what you were given. A new program is downloaded only after you approve its exact version. A
  sign-in is shared by the team, or each person uses their own.
- Schedules for plain commands. A job that is the same every time runs without a model.
- A [desktop app](harness/desktop/README.md), as a trial for Windows that you build yourself. Work goes
  on when its window is closed.

```mermaid
flowchart LR
  you[You] -->|goal and checks| task[Task]
  task --> engine["Engine: Claude Code, Codex,<br/>your model or a command"]
  engine --> checks{Your checks}
  checks -->|pass| done[Proven done]
  checks -->|fail| wake[Next time stored]
  wake --> engine
  checks -->|needs you| ask[Asks you, with a reminder]
  ask --> engine
```

## Limits

- An engine that may run commands has your own rights. It could do anything you can, including
  approving its own request. This covers command engines, and Claude Code or Codex when they may
  run commands.
- Codex and command engines report no cost, so a money limit cannot work for them. A task with one
  stops and waits, and you have to cancel it and create it again without the limit.
- A sleeping or switched-off computer does nothing. Work that fell due runs once when it is next on.
- A check proves what it checks and no more. Files that can steer a check, such as `conftest.py`,
  cannot be listed completely, so protect what matters with `--protect`.
- Tested on Windows only. Support for macOS and Linux is written but has not been run there.
- Hosting it for other people is bound by Claude's and OpenAI's own terms
  ([summary](docs/research/harness-engines.md#terms-subscription-logins-versus-api-keys), not legal
  advice).
- How it searches files and what stays in the conversation is measured in
  [harness/bench/README.md](harness/bench/README.md).

## Read more

- [Guide](harness/docs/GUIDE.md): tasks, checks, engines, skills, the web page, hosting and
  troubleshooting.
- [Specification](harness/SPEC.md) and [architecture](harness/docs/ARCHITECTURE.md).
- [Case study: the paperwork app](docs/case-studies/paperwork-app.md). It files claims with a
  simulated office, and the harness stays on one until the office's signed receipt arrives.

The product is in [harness/](harness/). The rest of the repository is the paperwork app.
