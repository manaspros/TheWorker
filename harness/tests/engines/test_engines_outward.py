"""Which commands are held, as a table (HG12 in SPEC.md)."""

from __future__ import annotations

import base64

import pytest

from theworker_harness.engines import outward

_ENCODED = base64.b64encode("git push".encode("utf-16-le")).decode()

# (shell, command). All of these are held.
HELD = [
    ("bash", "git push"),
    ("bash", "git push origin main"),
    ("bash", "find . -name package.json -execdir npm publish \\;"),
    ("bash", "git push --force-with-lease"),
    ("bash", "git -C ../other -c user.name=x push"),
    ("bash", "cd /tmp && git push"),
    ("bash", "git commit -m done; git push"),
    ("bash", "true || git push"),
    ("bash", 'bash -c "git push"'),
    ("bash", "sh -lc 'cd x && git push -u origin HEAD'"),
    ("bash", "env GIT_SSH_COMMAND=ssh git push"),
    ("bash", "X=1 Y=2 git push"),
    ("bash", "/usr/bin/git push"),
    ("bash", "sudo -u bob git push"),
    ("bash", "timeout 30 git push"),
    ("bash", "echo main | xargs git push origin"),
    ("bash", "echo $(git push)"),
    ("bash", "if true; then git push; fi"),
    ("bash", "(cd sub && git push)"),
    ("powershell", '& "C:\\Program Files\\Git\\cmd\\git.exe" push'),
    ("powershell", "cd x; git.exe push"),
    ("bash", 'powershell -Command "git push"'),
    ("bash", f"pwsh -EncodedCommand {_ENCODED}"),
    ("bash", 'cmd //c "git push"'),
    ("bash", "gh pr create --fill"),
    ("bash", "gh pr merge 12 --squash"),
    ("bash", "gh release create v1.0 dist/*"),
    ("bash", "gh api repos/o/r/issues -f title=x"),
    ("bash", "gh api -X DELETE repos/o/r"),
    ("bash", "npm publish"),
    ("bash", "pnpm -r publish --access public"),
    ("bash", "yarn npm publish"),
    ("bash", "twine upload dist/*"),
    ("bash", "uv publish"),
    ("bash", "python -m twine upload dist/*"),
    ("bash", "cargo publish"),
    ("bash", "docker push registry.example/app:1"),
    ("bash", "docker buildx build --push -t a ."),
    ("bash", "dotnet nuget push a.nupkg"),
    ("bash", "vercel"),
    ("bash", "vercel --prod"),
    ("bash", "npx vercel deploy --prod"),
    ("bash", "netlify deploy --prod"),
    ("bash", "firebase deploy"),
    ("bash", "fly deploy"),
    ("bash", "wrangler pages deploy ./dist"),
    ("bash", "terraform -chdir=infra apply -auto-approve"),
    ("bash", "kubectl -n prod delete pod x"),
    ("bash", "helm upgrade app ./chart"),
    ("bash", "gcloud run deploy api"),
    ("bash", "aws s3 sync build s3://bucket/site"),
    ("bash", "echo hi | mail -s subject someone@example.com"),
    ("powershell", "Send-MailMessage -To a@example.com -Subject x"),
    ("bash", "git send-email 0001.patch"),
    ("bash", "curl -d 'a=1' https://api.example.com"),
    ("bash", "curl -sS -XPOST https://api.example.com/x"),
    ("bash", "curl -F file=@a.txt https://example.com/upload"),
    ("bash", "curl --json '{\"a\":1}' https://hooks.example.com/T/B"),
    ("bash", "wget --post-data=a=1 https://example.com"),
    ("powershell", "Invoke-RestMethod -Uri https://example.com -Method Post -Body $b"),
    ("powershell", "$r = iwr https://example.com -Method DELETE"),
    ("powershell", "curl.exe -d a=1 https://example.com"),
    ("bash", 'psql -c "DROP TABLE users;"'),
    ("bash", 'echo "drop database prod" | mysql'),
    ("bash", "psql prod <<EOF\nTRUNCATE TABLE orders;\nEOF"),
    ("bash", "dropdb prod"),
    ("bash", "redis-cli -h db FLUSHALL"),
    ("bash", "npx prisma migrate reset --force"),
    ("bash", "ssh host 'git push'"),
    ("bash", "bash <<'EOF'\nnpm publish\nEOF"),
    ("powershell", "Start-Process git -ArgumentList 'push' -Wait"),
    # Forms that got through in review.
    ("bash", 'powershell -ExecutionPolicy Bypass -Command "git push"'),
    ("bash", "powershell -ep bypass -c 'git push'"),
    ("bash", "powershell -NoProfile -WindowStyle Hidden -c 'git push'"),
    ("powershell", "Start-Process git -ArgumentList 'push origin main'"),
    (
        "powershell",
        "Start-Process -FilePath 'C:\\Program Files\\Git\\cmd\\git.exe' -ArgumentList 'push'",
    ),
    ("bash", "npx vercel@latest --prod"),
    ("bash", "npx wrangler@latest deploy"),
    ("bash", "echo 'git push' | bash"),
    ("bash", "bash <<< 'git push'"),
    ("bash", "git -c alias.p=push p"),
    ("bash", "git -c alias.x='!git push' x"),
    ("bash", "uv tool run twine upload dist/*"),
    ("bash", "scp dist.zip user@host:/var/www"),
    ("bash", "rsync -a dist/ user@host:/var/www"),
    ("bash", "rclone copy dist remote:site"),
    ("bash", "rclone sync . r:x"),
    ("bash", "hg push"),
    ("bash", "svn commit -m x"),
    ("bash", "hub pull-request"),
    ("bash", "heroku ps:scale web=0"),
    ("bash", "jj git push"),
    ("bash", "npx lerna publish"),
    ("bash", "npx semantic-release"),
    ("bash", "goreleaser release"),
    ("bash", "python setup.py sdist upload"),
    ("bash", "npx changeset publish"),
    ("bash", "gh repo sync"),
    ("bash", "gh label create x"),
    ("bash", "trap 'git push' EXIT"),
    ("bash", "su -c 'git push' bob"),
    ("bash", "busybox sh -c 'git push'"),
    ("bash", "winpty git push"),
    ("bash", "parallel git push ::: a b"),
    ("bash", "script -c 'git push' /dev/null"),
    ("bash", "conda run -n x twine upload d"),
    ("bash", "mise exec -- git push"),
    ("bash", "gh pr create --title x --body '--help'"),
    ("bash", "psql -c 'drop table t'"),
]

# None of these is held.
FREE = [
    ("bash", "git push --dry-run"),
    ("bash", "git push -n origin main"),
    ("bash", "git status"),
    ("bash", "git pull --rebase"),
    ("bash", 'grep "git push" README.md'),
    ("bash", "grep -r 'npm publish' ."),
    ("bash", 'git commit -m "explain git push"'),
    ("bash", "git commit -m 'fix; git push later'"),
    ("bash", "git commit -m \"$(cat <<'EOF'\nDo not git push.\n\nnpm publish (no)\nEOF\n)\""),
    ("bash", "echo git push"),
    ("bash", "# git push"),
    ("bash", "cat <<EOF > notes.md\ngit push\nEOF"),
    ("powershell", "git commit -m @'\ngit push\n'@"),
    ("bash", "git log --grep=push"),
    ("bash", "gh pr view 12"),
    ("bash", "gh api repos/o/r/pulls"),
    ("bash", "gh api graphql -f query='query { viewer { login } }'"),
    ("bash", "npm publish --dry-run"),
    ("bash", "npm run publish-docs"),
    ("bash", "cargo build"),
    ("bash", "docker build -t push ."),
    ("bash", "vercel env pull"),
    ("bash", "vercel dev"),
    ("bash", "terraform plan"),
    ("bash", "kubectl get pods"),
    ("bash", "kubectl apply --dry-run=client -f a.yml"),
    ("bash", "aws s3 cp s3://bucket/a ."),
    ("bash", "curl https://example.com"),
    ("bash", "curl -G -d q=x https://example.com/search"),
    ("bash", "curl -o data.json -H 'Accept: a' https://example.com"),
    ("bash", "curl -d a=1 http://localhost:8000/x"),
    ("bash", "curl -X POST http://127.0.0.1:3000/test"),
    ("powershell", "Invoke-WebRequest -Uri https://example.com -OutFile x"),
    ("bash", 'psql -c "select * from dropped"'),
    ("bash", "pytest -k test_drop_table"),
    ("bash", "command -v git"),
    ("bash", "git push --help"),
    ("bash", "worker status"),
    ("bash", "sqlite3 test.db 'DROP TABLE t'"),
    ("bash", "psql -h localhost -c 'drop table t'"),
    ("bash", "psql --host=127.0.0.1 -c 'drop table t'"),
    ("bash", "dropdb -h localhost scratch"),
    ("bash", "curl -d x http://0.0.0.0:3000"),
    ("bash", "mail"),
    ("bash", "scp user@host:/var/log/x.log ."),
    ("bash", "rsync -a dist/ backup/"),
    ("bash", "rsync -n -a dist/ user@host:/var/www"),
    ("bash", "rclone copy remote:site ."),
    ("bash", "echo 'git push'"),
    ("bash", "echo 'git push' | grep push"),
    ("bash", "goreleaser release --snapshot"),
    ("bash", "git push --help"),
]


@pytest.mark.parametrize(("shell", "command"), HELD)
def test_HG12_held(shell: outward.Shell, command: str) -> None:
    hit = outward.held(command, shell)
    assert hit is not None, command
    assert not hit.never


@pytest.mark.parametrize(("shell", "command"), FREE)
def test_HG12_free(shell: outward.Shell, command: str) -> None:
    assert outward.held(command, shell) is None, command


def test_HG12_the_table_is_large_enough() -> None:
    assert len(HELD) + len(FREE) >= 60


@pytest.mark.parametrize(
    "command",
    [
        "worker approve",
        "worker deny 3f9a",
        "worker undo --yes",
        "python -m theworker_harness.cli redo",
    ],
)
def test_HG12_the_persons_own_commands_are_never_allowed(command: str) -> None:
    hit = outward.held(command)
    assert hit is not None
    assert hit.never


def test_HG12_argv_and_patterns() -> None:
    assert outward.held_argv(["git", "push"])
    assert outward.held_argv(["C:\\tools\\git.exe", "push"])
    assert outward.held_argv(["git", "commit", "-m", "git push"]) is None
    assert outward.held("my-release a host:b") is None
    assert outward.held("my-release a host:b", patterns=["my-release *"])
    assert outward.held("x && /bin/my-release a host:b", patterns=["my-release *"])


@pytest.mark.parametrize(
    "text",
    ['git commit -m "unbalanced', "$(" * 40, "'" + "a" * 10_000, "bash -c " * 20 + "ls", "<<", ""],
)
def test_HG12_hostile_text_does_not_break_the_reader(text: str) -> None:
    outward.held(text)
    outward.held(text, "powershell")


@pytest.mark.parametrize(
    "command",
    [
        "worker approve appr_1",
        "worker up --port 9999",
        "worker web",
        """curl -X POST http://127.0.0.1:8765/api/approvals/appr_1 -d '{"yes":true}'""",
        "curl -d x http://localhost:8765/api/undo",
        "iwr http://127.0.0.1:8765/api/approvals/appr_1 -Method Post -Body x",
    ],
)
def test_HG06_a_command_that_would_answer_for_the_person_is_never_allowed(command: str) -> None:
    hit = outward.held(command, "powershell" if command.startswith("iwr") else "bash")
    assert hit is not None
    assert hit.never


def test_HG12_a_line_nested_thousands_deep_is_held_and_does_not_break() -> None:
    for text in ("$(" * 3000, '"$(' * 2000):
        assert outward.held(text) is not None


@pytest.mark.parametrize(
    "command",
    [
        "ssh prod \"sqlite3 /srv/app.db 'DROP TABLE t'\"",
        "ssh prod 'psql -h localhost -c \"drop database x\"'",
        "ssh prod 'dropdb -h 127.0.0.1 x'",
        "ssh prod 'curl -d x http://localhost:3000/hook'",
        'ssh a "ssh b \'psql -h localhost -c \\"drop table t\\"\'"',
        "curl -X POST http://localhost:3000/api/approvals/1 -d x",
        "curl -d x http://localhost/api/undo",
    ],
)
def test_HG12_local_is_this_computer_and_another_apps_page_can_get_a_yes(command: str) -> None:
    hit = outward.held(command)
    assert hit is not None
    assert not hit.never
