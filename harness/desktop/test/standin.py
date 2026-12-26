"""The stand-in registries of the harness's own tests, as a program of its own for `service.ts`.

Prints one line of JSON with the variables that lead to them, and ends when its input is closed.
Run it with the Python of the harness's tests, from the folder `harness`.
"""

import json
import sys
from pathlib import Path

from tests.connect.test_packages import Registry
from tests.connect.test_wheels import Index, pack

folder = Path(sys.argv[1])
(folder / "published").mkdir(parents=True)
(folder / "uv.toml").write_text("", "utf-8")
index, npm = Index(folder / "published"), Registry()
index.kind = "application/vnd.pypi.simple.v1+json"
pack(index.folder, needs="helper>=1")
pack(index.folder, name="helper", version="2.0", points="")
npm.publish("1.4.2", folder / "ran")
print(
    json.dumps(
        {
            "UV_DEFAULT_INDEX": f"{index.url}/simple/",
            "UV_CACHE_DIR": str(folder / "uv-cache"),
            "UV_CONFIG_FILE": str(folder / "uv.toml"),
            "npm_config_registry": npm.url,
            "npm_config_cache": str(folder / "npm-cache"),
            "npm_config_userconfig": str(folder / "no-npmrc"),
            "npm_config_globalconfig": str(folder / "no-npmrc-of-all"),
            "WORKER_SETTINGS_FROM": str(folder / "nobody"),
        }
    ),
    flush=True,
)
sys.stdin.read()
print(json.dumps({"python": index.asked, "npm": npm.asked}), flush=True)
