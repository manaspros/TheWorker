// Makes the pair of keys for updates, once. `node scripts/update-key.mjs <file for the private key>`
// The private one goes where you say, never into a git work tree. Its name ends in .update-key, which
// .gitignore knows, for the day when somebody copies it. Who has it can make updates that every
// installed app takes. If it is lost, no installed app can be updated from inside any more.
import { generateKeyPairSync } from "node:crypto";
import { existsSync, realpathSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";

const root = join(import.meta.dirname, "..");
const [given] = process.argv.slice(2);
if (!given) throw new Error("Say where the private key goes, such as a file in your password store.");
if (!given.endsWith(".update-key")) throw new Error("Give the file a name that ends in .update-key.");
// Where it really lands, also through a link or a junction. The folder has to be there already.
const folder = realpathSync.native(dirname(resolve(given)));
const file = join(folder, basename(resolve(given)));
for (let at = folder; ; at = dirname(at)) {
  if (existsSync(join(at, ".git"))) throw new Error(`Not there: ${at} is under git, so the private key could be committed.`);
  if (dirname(at) === at) break;
}
const known = join(root, "installer", "update-key.pem");
if (existsSync(known)) throw new Error(`There is a key already: ${known}. With another one, installed apps would refuse your updates.`);
const { publicKey, privateKey } = generateKeyPairSync("ed25519");
writeFileSync(file, privateKey.export({ type: "pkcs8", format: "pem" }), { flag: "wx", mode: 0o600 });
writeFileSync(known, publicKey.export({ type: "spki", format: "pem" }), { flag: "wx" });
console.log(`Private key: ${file}\nPublic key, to be committed: ${known}`);
