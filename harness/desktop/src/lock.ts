/**
 * Only one copy of the app runs. Windows can keep the lock file of a killed copy open for some
 * seconds after its end. A new copy then finds the lock held and nobody to hand over to, and would
 * quit without a word. So the holder writes down its process ID, and the lock of a dead one is waited for.
 */
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";
import { isAlive } from "./harness.js";

const MOST_MS = 60_000;

function holder(file: string): number | null {
  try {
    return existsSync(file) ? (JSON.parse(readFileSync(file, "utf8")) as { pid: number }).pid : null;
  } catch {
    return null; // half written
  }
}

/** `take` asks for the lock. Electron waits some seconds in it when the holder does not answer. */
export async function onlyOne(take: () => boolean, file: string, note: (what: string) => void, most = MOST_MS): Promise<boolean> {
  for (const from = Date.now(); !take(); await sleep(200)) {
    const pid = holder(file);
    if (pid === null || isAlive(pid) || Date.now() - from > most) return false;
    note("lock-of-a-dead-copy");
  }
  writeFileSync(file, JSON.stringify({ pid: process.pid }));
  return true;
}
