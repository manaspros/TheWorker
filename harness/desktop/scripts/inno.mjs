// Gets the one version of Inno Setup that makes our setup file, into var/. Nothing is installed: it runs in
// its own portable mode. A file with another checksum is not started.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const VERSION = "7.1.1";
const SHA256 = "8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0";
const FROM = `https://github.com/jrsoftware/issrc/releases/download/is-${VERSION.replaceAll(".", "_")}/innosetup-${VERSION}-x64.exe`;

export async function inno(root) {
  const folder = join(root, "var", `inno-${VERSION}`);
  const compiler = join(folder, "ISCC.exe");
  if (existsSync(compiler)) return compiler;
  const answer = await fetch(FROM);
  if (!answer.ok) throw new Error(`${FROM}: ${answer.status}`);
  const file = Buffer.from(await answer.arrayBuffer());
  const found = createHash("sha256").update(file).digest("hex");
  if (found !== SHA256) throw new Error(`Inno Setup has the checksum ${found}, and not the one that is written here. It was not started.`);
  const downloaded = join(root, "var", `innosetup-${VERSION}-x64.exe`);
  mkdirSync(join(root, "var"), { recursive: true });
  writeFileSync(downloaded, file);
  execFileSync(downloaded, ["/PORTABLE=1", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", `/DIR=${folder}`]);
  return compiler;
}
