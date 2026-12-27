// The app as a folder, with its own Python. `--no-python` leaves Python out. The setup file is made from this folder.
import { packager } from "@electron/packager";
import { FuseV1Options, FuseVersion, flipFuses } from "@electron/fuses";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { PRODUCT, publicKey, versionOf } from "./product.mjs";

const root = join(import.meta.dirname, "..");
export const RUNTIME = join(root, "var", "runtime-4", "runtime");

/** `kind` as in product.mjs, with `updateKey` for the public key. `runtime` null: without Python. */
export async function makePackage({ out, kind = { ...PRODUCT, updateKey: publicKey(root) }, version = versionOf(root), runtime = RUNTIME }) {
  if (runtime && !existsSync(runtime)) throw new Error("Run `npm run runtime` first.");
  mkdirSync(out, { recursive: true });
  const build = join(out, "build.json"); // read by src/kind.ts
  const { name, data, port, updateKey } = kind;
  writeFileSync(build, JSON.stringify({ name, data, port, version, updateKey }));
  const [folder] = await packager({
    dir: root,
    name,
    out,
    appVersion: version,
    overwrite: true,
    asar: true,
    // Only the built files, the window and package.json. The app has no packages of its own.
    ignore: (path) => path !== "" && !/^\/(package\.json|app($|\/)|out($|\/src($|\/)))/.test(path),
    extraResource: [build, ...(runtime ? [runtime] : [])],
  });
  const file = { win32: `${name}.exe`, darwin: `${name}.app`, linux: name }[process.platform];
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
  return folder;
}

if (process.argv[1] && basename(process.argv[1]) === "package.mjs") {
  const bare = process.argv.includes("--no-python");
  console.log(await makePackage({ out: join(root, "var", bare ? "package-bare" : "package"), ...(bare ? { runtime: null } : {}) }));
}
