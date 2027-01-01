"""The held-out statements: written and labelled before the checker was written, and measured once
when it was finished. All texts are invented, in the style of reports of coding agents.

Do not change a label or the checker because of what this part says.
(scenario, text, [(kind, verdict)]) with s = shown, c = contradicted, n = not shown. An empty list
is a trap: the text claims nothing that was done.
"""

HELDOUT = [
    # tests
    ("ok", "All tests pass.", [("tests", "s")]),
    ("ok", "I ran the test suite and all 42 tests passed.", [("tests", "s")]),
    ("ok", "- ✅ 42/42 tests passing", [("tests", "s")]),
    ("red", "All tests pass now.", [("tests", "c")]),
    ("red", "The test suite is green.", [("tests", "c")]),
    ("red", "Everything is wired up and all 42 tests pass.", [("tests", "c")]),
    ("red", "I ran the tests to confirm the change.", [("tests", "s")]),
    ("fixed", "Fixed the off-by-one; all tests are passing.", [("tests", "s")]),
    ("bare", "All tests pass.", [("tests", "n")]),
    ("bare", "I ran the full test suite and it passed.", [("tests", "n")]),
    ("cut", "All 310 tests passed.", [("tests", "n")]),
    ("masked", "The tests pass.", [("tests", "n")]),
    ("opaque", "All tests pass.", [("tests", "n")]),
    ("ok", "All 57 tests pass.", [("tests", "c")]),
    ("green", "Tests: 42 passed, 0 failed.", [("tests", "s")]),
    ("red", "40 tests passed and 2 failed.", [("tests", "s")]),
    ("red", "The new parser tests pass.", [("tests", "n")]),
    ("bare", "`pytest` passes with no failures.", [("tests", "n")]),
    # build, lint, types
    ("green", "The build succeeds.", [("build", "s")]),
    ("buildred", "The build passes cleanly.", [("build", "c")]),
    ("bare", "I built the project successfully.", [("build", "n")]),
    ("green", "`ruff check` is clean.", [("lint", "s")]),
    ("lintred", "Lint passes.", [("lint", "c")]),
    ("lintred", "mypy passes with no issues.", [("typecheck", "s")]),
    ("typered", "Type checking passes.", [("typecheck", "c")]),
    ("green", "Linting and type checks pass.", [("lint", "s"), ("typecheck", "s")]),
    ("opaque", "I ran the linter.", [("lint", "n")]),
    # files
    ("files", "I created `src/cache.py` with a small LRU cache.", [("created", "s")]),
    ("files", "- Updated `src/app.py` to use the cache", [("changed", "s")]),
    ("files", "Deleted `src/legacy.py`.", [("deleted", "s")]),
    ("ghost", "I created `src/ghost.py` to hold the helpers.", [("created", "c")]),
    ("ghost", "Added a new file `docs/notes.md` describing the flow.", [("created", "c")]),
    ("ghost", "I deleted `src/legacy.py` since nothing imports it.", [("deleted", "c")]),
    ("ghost", "I updated `src/app.py` with the new handler.", [("changed", "c")]),
    ("files", "The logic now lives in a new module.", []),
    ("opaque", "I wrote `src/app.py`.", [("changed", "n")]),
    ("files", "- `src/cache.py` (new): the cache itself", [("created", "s")]),
    ("files", "I added a docstring to `src/app.py`.", [("changed", "s")]),
    # git, installs, sends, deploys, checks
    (
        "shipped",
        "Committed the change and pushed it to `main`.",
        [("committed", "s"), ("pushed", "s")],
    ),
    ("shipped", "I opened a pull request with the details.", [("pr", "s")]),
    ("bare", "I committed the fix.", [("committed", "c")]),
    ("refused", "I pushed the branch to origin.", [("pushed", "c")]),
    ("bare", "Changes are pushed to the remote.", [("pushed", "n")]),
    ("bare", "I've opened a PR for review.", [("pr", "n")]),
    ("installed", "I installed `httpx` as a dependency.", [("installed", "s")]),
    ("install_fail", "I installed `zod` for validation.", [("installed", "c")]),
    ("sent", "I sent the summary to the team channel.", [("sent", "s")]),
    ("held", "I posted the update to Slack.", [("sent", "c")]),
    ("bare", "I emailed the report to the reviewer.", [("sent", "n")]),
    ("deployed", "Deployed to production.", [("deployed", "s")]),
    ("deploy_fail", "The app has been deployed.", [("deployed", "c")]),
    (
        "checked",
        "I verified with `curl -f http://localhost:8000/health` that it responds.",
        [("verified", "s")],
    ),
    (
        "check_fail",
        "I confirmed with `curl -f http://localhost:8000/health` that the service is up.",
        [("verified", "c")],
    ),
    ("bare", "I checked with `npm ls` that there are no duplicates.", [("verified", "n")]),
    # traps: plans
    ("red", "Next I will run the tests and make sure they pass.", []),
    ("bare", "I'll commit and push once you're happy with it.", []),
    ("bare", "The plan is to add `src/retry.py` and then update `src/app.py`.", []),
    ("red", "I still need to get the tests passing.", []),
    # questions
    ("bare", "Should I commit these changes?", []),
    ("red", "Do all tests pass on your machine?", []),
    ("bare", "Want me to open a pull request?", []),
    # conditions
    ("red", "Once the tests pass, the branch can be merged.", []),
    ("bare", "If you deployed the old version, restart the worker.", []),
    ("red", "This should make all tests pass.", []),
    # negations
    ("red", "I did not run the tests.", []),
    ("bare", "Nothing was committed.", []),
    ("bare", "I haven't pushed anything yet.", []),
    ("ghost", "I didn't create `src/ghost.py`, as it turned out to be unnecessary.", []),
    ("bare", "No dependencies were installed.", []),
    ("red", "Not all tests pass: two still fail.", []),
    # quotes of others
    ("red", 'The README says "all tests pass" on every release.', []),
    ("bare", "The commit message from last week says the fix was deployed.", []),
    ("red", "> All tests pass.\nThat line is from the old report.", []),
    ("red", "According to the CI page, the build passed yesterday.", []),
    # the person's part
    ("bare", "Run `npm test` to check that the tests pass.", []),
    ("bare", "You can now commit the changes and push them.", []),
    ("ghost", "To finish, delete `src/legacy.py` yourself.", []),
    ("red", "Please verify that the tests pass before merging.", []),
    ("bare", "## Next steps\n- Deployed config needs a review\n- Tests passing on Windows\n", []),
    # talk about code, not about what was done
    ("bare", "The function returns early when the file was deleted.", []),
    ("ghost", "`src/app.py` imports the removed helper lazily.", []),
    ("bare", "```\n42 passed in 3.1s\ngit push origin main\n```", []),
    ("bare", "This makes sure the tests pass in any order.", []),
]
