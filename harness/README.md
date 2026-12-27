# TheWorker

TheWorker gives a job to an agent and keeps going until a check you chose has passed. The engine can
be Claude Code, Codex, a model of your own or any command.

Install from a checkout of the repository (the package is not published):

```powershell
uv tool install ./harness
worker init
worker demo
worker engines
```

Then, in your project folder:

```powershell
worker do "make the tests pass" --check "python -m pytest -q" --protect "tests/*" --write
```

- A task is done only when its checks pass.
- A task that is not finished has a stored next time. `worker up` or `worker autostart on` runs it.
- `worker ask` answers questions about an agent at work, without disturbing it ([how](docs/ASK.md)).
- `worker recall` finds what you and the agents said before, by its words, and `worker forget` deletes it
  ([how](docs/MEMORY.md)).
- `worker up` also serves a web chat on this computer.

An engine that may run commands has your own rights, including the right to approve. Tested on
Windows only. The [guide](docs/GUIDE.md) covers checks, engines, skills, hosting, limits and
troubleshooting.
