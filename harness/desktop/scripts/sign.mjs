// Writes `<setup file>.proof`. The private key stays with the person who makes the releases.
import { createPrivateKey } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { versionOf } from "./product.mjs";

const root = join(import.meta.dirname, "..");

export async function signFile(file, version, key) {
  const { prove } = await import("../out/src/update.js"); // the same code that the app checks with
  const proof = await prove(file, { app: "TheWorker", version, platform: "win32-x64" }, createPrivateKey(key));
  writeFileSync(`${file}.proof`, JSON.stringify(proof, null, 2));
  return `${file}.proof`;
}

if (process.argv[1] && basename(process.argv[1]) === "sign.mjs") {
  const [file = ""] = process.argv.slice(2);
  const key = process.env.WORKER_UPDATE_KEY ?? "";
  if (!existsSync(file) || !existsSync(key)) throw new Error("Use: node scripts/sign.mjs <setup file>, with WORKER_UPDATE_KEY as the path of the private key.");
  console.log(await signFile(file, versionOf(root), readFileSync(key, "utf8")));
}
