// A folder that can be tried without an installer and without a signature. `--no-python` leaves Python out.
import { packager } from "@electron/packager";
import { FuseV1Options, FuseVersion, flipFuses } from "@electron/fuses";
import { existsSync } from "node:fs";
import { join } from "node:path";

const root = join(import.meta.dirname, "..");
const bare = process.argv.includes("--no-python");
const runtime = join(root, "var", "runtime-4", "runtime");
if (!bare && !existsSync(runtime)) throw new Error("Run `npm run runtime` first.");

const [folder] = await packager({
  dir: root,
  name: "TheWorker trial",
  out: join(root, "var", bare ? "package-4-bare" : "package-4"),
  overwrite: true,
  asar: true,
  // Only the built files, the window and package.json. The app has no packages of its own.
  ignore: (path) => path !== "" && !/^\/(package\.json|app($|\/)|out($|\/src($|\/)))/.test(path),
  extraResource: bare ? [] : [runtime],
});
const file = { win32: "TheWorker trial.exe", darwin: "TheWorker trial.app", linux: "TheWorker trial" }[process.platform];
await flipFuses(join(folder, file), {
  version: FuseVersion.V1,
  [FuseV1Options.RunAsNode]: false,
  [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
  [FuseV1Options.EnableNodeCliInspectArguments]: false,
  [FuseV1Options.OnlyLoadAppFromAsar]: true,
  [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
  [FuseV1Options.EnableCookieEncryption]: true,
  [FuseV1Options.GrantFileProtocolExtraPrivileges]: false,
});
console.log(folder);
