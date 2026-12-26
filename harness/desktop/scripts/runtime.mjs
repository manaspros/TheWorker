// Makes var/runtime-4/runtime: a Python of its own with the harness from this repository in it. Needs uv.
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, readdirSync } from "node:fs";
import { join } from "node:path";

const root = join(import.meta.dirname, "..");
const [made, base, wheels] = ["runtime-4/runtime", "python", "wheels-4"].map((n) => join(root, "var", n));
const uv = (...args) => execFileSync("uv", args, { cwd: root, stdio: "inherit" });

mkdirSync(wheels, { recursive: true });
uv("build", "--wheel", "-o", wheels, join(root, ".."));
if (!existsSync(made)) {
  uv("python", "install", "3.12", "--install-dir", base);
  const from = readdirSync(base).find((n) => n.startsWith("cpython-3.12."));
  // Not needed to run the harness: the C headers, Tk, IDLE and Python's own tests.
  const extra = /[\\/](include|libs|tcl|share|idlelib|tkinter|turtledemo|ensurepip|test|__pycache__)$/;
  cpSync(join(base, from), made, { recursive: true, dereference: true, filter: (path) => !extra.test(path) });
}
const python = join(made, process.platform === "win32" ? "python.exe" : "bin/python3");
const wheel = join(wheels, readdirSync(wheels).filter((n) => n.endsWith(".whl")).sort().at(-1));
uv("pip", "install", "--python", python, "--break-system-packages", "--reinstall-package", "theworker-harness", wheel);
// The harness installs a service in Python with uv. A new computer has none.
uv("pip", "install", "--python", python, "--target", join(made, "tools"), "uv==0.7.19");
execFileSync(python, ["-I", "-m", "compileall", "-q", join(made, process.platform === "win32" ? "Lib" : "lib")]);
