/**
 * Which build of the app this is. `scripts/package.mjs` writes `build.json` beside the package, because the
 * name of the product, the one of a test and the key for updates are not the same.
 */
import { app } from "electron";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export interface Kind {
  /** Also the name of the data folder, the Start menu entry and the entry for starting after sign-in. */
  name: string;
  data: string;
  port: number;
  version: string;
  /** The public key that an update must be signed for. null: this build takes no update. */
  updateKey: string | null;
}

const TRIAL: Kind = { name: "TheWorker trial", data: "TheWorker trial 4", port: 8868, version: app.getVersion(), updateKey: null };

/** The environment counts only for a build that is not packaged: there the tests need another key. */
export function readKind(): Kind {
  const file = app.isPackaged ? join(process.resourcesPath, "build.json") : process.env.WORKER_APP_BUILD;
  return file && existsSync(file) ? { ...TRIAL, ...(JSON.parse(readFileSync(file, "utf8")) as Partial<Kind>) } : TRIAL;
}
