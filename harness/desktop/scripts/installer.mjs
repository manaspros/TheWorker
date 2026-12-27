// Makes the setup file for Windows from the folder that `npm run package` made. With a private key, also its proof.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { inno } from "./inno.mjs";
import { PRODUCT, versionOf } from "./product.mjs";
import { signFile } from "./sign.mjs";

const root = join(import.meta.dirname, "..");

/** `kind` as in product.mjs. `fast`: for a test, bigger and quicker. */
export async function makeInstaller({ source, out, kind = PRODUCT, version = versionOf(root), fast = false }) {
  if (process.platform !== "win32") throw new Error("The setup file is made on Windows.");
  const file = `${kind.name.replaceAll(" ", "-")}-Setup-${version}`;
  mkdirSync(out, { recursive: true });
  const mark = join(out, `${file}.mark`); // in each folder that the setup makes, so that it deletes no other
  writeFileSync(mark, kind.id);
  // 64 MB is what the packer looks back at. More makes it a little smaller, and needs far more memory here.
  const words = { Name: kind.name, Id: kind.id, Data: kind.data, Version: version, Source: source, Out: out, Base: file, Mark: mark, Pack: fast ? "lzma2/fast" : "lzma2/normal" };
  try {
    execFileSync(await inno(root), ["/Qp", ...Object.entries(words).map(([k, v]) => `/D${k}=${v}`), join(root, "installer", "setup.iss")], { stdio: "inherit" });
  } finally {
    rmSync(mark);
  }
  return join(out, `${file}.exe`);
}

if (process.argv[1] && basename(process.argv[1]) === "installer.mjs") {
  const source = join(root, "var", "package", `${PRODUCT.name}-win32-x64`);
  if (!existsSync(join(source, `${PRODUCT.name}.exe`))) throw new Error("Run `npm run package` first.");
  const made = await makeInstaller({ source, out: join(root, "var", "setup") });
  console.log(`${made}\n${(statSync(made).size / 1e6).toFixed(0)} MB`);
  const key = process.env.WORKER_UPDATE_KEY;
  if (key) console.log(await signFile(made, versionOf(root), readFileSync(key, "utf8")));
  else console.log("Not signed as an update: WORKER_UPDATE_KEY names no private key. It installs, but the app does not take it as an update.");
}
