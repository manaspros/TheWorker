// What the product is called, and where it keeps its data. A test build has names of its own.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

/** `id` is how Windows knows that a new setup belongs to an installed one. It never changes. */
export const PRODUCT = { name: "TheWorker", id: "TheWorker.Desktop.6f0b1c52", data: "TheWorker", port: 8870 };
export const versionOf = (root) => JSON.parse(readFileSync(join(root, "package.json"), "utf8")).version;

/** The public half of the key that signs updates. Until the owner made one, a build takes no update. */
export function publicKey(root) {
  const file = join(root, "installer", "update-key.pem");
  return existsSync(file) ? readFileSync(file, "utf8") : null;
}
