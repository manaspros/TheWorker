/** Ends the harness of every throwaway place that a broken test left behind, and nothing else. */
import { readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { cleanUp, pidOf, type Place } from "./help.js";

void (async () => {
  for (const name of readdirSync(tmpdir()).filter((n) => n.startsWith("worker-app-"))) {
    const root = join(tmpdir(), name);
    const p = { root, data: join(root, "app"), home: join(root, "home"), work: join(root, "work"), port: 0, env: {} } as unknown as Place;
    try {
      const pid = pidOf(p);
      if (pid === null) continue;
      await cleanUp(p);
      console.log(`${name}: ${pid} ended or gone`);
    } catch (error) {
      console.log(`${name}: ${String(error)}`);
    }
  }
})();
