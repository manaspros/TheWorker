"""Code mode: the model writes a small program that calls the bot's tools (docs/CODE-MODE.md).

`connect.tools.for_run` offers `tools.tools(...)` in place of the direct ones. Every call of a
program goes through `connect.broker`. `run.go_on` continues programs that waited for a person.
"""
