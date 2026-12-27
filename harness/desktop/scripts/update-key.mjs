// Makes the pair of keys for updates, once. `node scripts/update-key.mjs <file for the private key>`
// The private one goes where you say, never into the repository. Who has it can make updates that every
// installed app takes. If it is lost, no installed app can be updated from inside any more.
import { generateKeyPairSync } from "node:crypto";
import { existsSync, writeFileSync } from "node:fs";
import { dirname, isAbsolute, join, relative, resolve } from "node:path";

const root = join(import.meta.dirname, "..");
const [given] = process.argv.slice(2);
if (!given) throw new Error("Say where the private key goes, such as a file in your password store.");
const file = resolve(given);
let top = root; // the folder of the whole repository
while (!existsSync(join(top, ".git")) && dirname(top) !== top) top = dirname(top);
const inside = relative(top, file);
if (!inside.startsWith("..") && !isAbsolute(inside)) throw new Error("Not into the repository: it is public.");
const known = join(root, "installer", "update-key.pem");
if (existsSync(known)) throw new Error(`There is a key already: ${known}. With another one, installed apps would refuse your updates.`);
const { publicKey, privateKey } = generateKeyPairSync("ed25519");
writeFileSync(file, privateKey.export({ type: "pkcs8", format: "pem" }), { flag: "wx", mode: 0o600 });
writeFileSync(known, publicKey.export({ type: "spki", format: "pem" }), { flag: "wx" });
console.log(`Private key: ${file}\nPublic key, to be committed: ${known}`);
