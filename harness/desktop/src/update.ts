/**
 * Whether a file is an update that we made. A setup file has a second small file beside it, `<file>.proof`,
 * with a signature over what it is and over its content. The public key is in the app, and the private one
 * is with the person who makes the releases. A checksum alone would prove nothing: who changes a file on
 * its way can change the checksum beside it too.
 */
import { createHash, createPublicKey, sign, verify, type KeyObject } from "node:crypto";
import { createReadStream, createWriteStream, existsSync, mkdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { join } from "node:path";
import { Transform } from "node:stream";
import { pipeline } from "node:stream/promises";

export interface Build {
  app: string;
  version: string;
  /** Such as win32-x64. */
  platform: string;
}
interface Content {
  size: number;
  sha256: string;
}
export type Proof = Build & Content & { signature: string };
export interface Taken {
  file: string;
  version: string;
  sha256: string;
}

export const signedFor = (p: Build & Content) => `worker-update 1\n${p.app}\n${p.version}\n${p.platform}\n${p.size}\n${p.sha256}\n`;

export async function contentOf(file: string): Promise<Content> {
  const hash = createHash("sha256");
  let size = 0;
  for await (const part of createReadStream(file)) {
    hash.update(part as Buffer);
    size += (part as Buffer).length;
  }
  return { size, sha256: hash.digest("hex") };
}

/** Used by `scripts/sign.mjs` and the tests. The app never has a private key. */
export async function prove(file: string, build: Build, key: KeyObject): Promise<Proof> {
  const all = { ...build, ...(await contentOf(file)) };
  return { ...all, signature: sign(null, Buffer.from(signedFor(all)), key).toString("base64") };
}

const numbers = (version: string) => (/^\d{1,5}\.\d{1,5}\.\d{1,5}$/.test(version) ? version.split(".").map(Number) : null);
export function isNewer(version: string, than: string): boolean {
  const [a, b] = [numbers(version), numbers(than)];
  const at = a?.findIndex((n, i) => n !== b?.[i]) ?? -1;
  return at >= 0 && a![at]! > (b?.[at] ?? Infinity);
}

function readProof(file: string): Proof | null {
  try {
    if (statSync(file).size > 5_000) return null;
    const p = JSON.parse(readFileSync(file, "utf8")) as Proof;
    const texts = [p.app, p.version, p.platform, p.sha256, p.signature];
    return texts.every((x) => typeof x === "string" && !/[\r\n]/.test(x)) && Number.isSafeInteger(p.size) ? p : null;
  } catch {
    return null;
  }
}

function holds(proof: Proof, key: string): boolean {
  try {
    return verify(null, Buffer.from(signedFor(proof)), createPublicKey(key), Buffer.from(proof.signature, "base64"));
  } catch {
    return false;
  }
}

/**
 * Copies the file into a folder of the app, and proves the copy: what is checked is what runs later, and
 * nobody changes it between the two. Throws the reason in words.
 */
export async function takeUpdate(file: string, into: string, key: string | null, now: Build): Promise<Taken> {
  try {
    createPublicKey(key ?? "");
  } catch {
    throw new Error("This copy of the app cannot check an update, because it was built without the key for it. Install the new version by hand, from where you got this one.");
  }
  if (!existsSync(`${file}.proof`)) throw new Error("There is no proof beside this file, so it is not used. An update has two files: the setup file, and one with the same name and “.proof” at its end. Put both into one folder.");
  const wrong = new Error("The proof does not hold: this file is damaged, or somebody else made it. It is not used. Delete it, and get the update again.");
  const proof = readProof(`${file}.proof`);
  if (!proof || !holds(proof, key!)) throw wrong;
  if (proof.app !== now.app) throw new Error("This is an update of another program.");
  if (proof.platform !== now.platform) throw new Error("This update is for another kind of computer.");
  if (!isNewer(proof.version, now.version))
    throw new Error(proof.version === now.version ? `This is the same version that you have, ${now.version}.` : `This is ${proof.version}, which is older than what you have, ${now.version}. An old version could not read your data any more.`);
  mkdirSync(into, { recursive: true });
  const copy = join(into, `setup-${proof.version}.exe`);
  const hash = createHash("sha256");
  let size = 0;
  try {
    await pipeline(createReadStream(file), new Transform({
      transform(part: Buffer, _, done) {
        hash.update(part);
        size += part.length;
        done(size > proof.size ? wrong : null, part);
      },
    }), createWriteStream(copy, { mode: 0o600 }));
    if (size !== proof.size || hash.digest("hex") !== proof.sha256) throw wrong;
  } catch (error) {
    rmSync(copy, { force: true });
    throw error;
  }
  return { file: copy, version: proof.version, sha256: proof.sha256 };
}
