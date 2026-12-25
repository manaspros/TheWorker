/** The tray icon, drawn here: a ring, filled while work runs, yellow when a task needs the person. */
import { nativeImage, type NativeImage } from "electron";
import type { State } from "./state.js";

const SIZE = 32;

export function iconFor(kind: State["kind"]): NativeImage {
  const [red, green, blue] = kind === "needs_you" ? [255, 214, 10] : kind === "off" ? [120, 120, 120] : [255, 255, 255];
  const filled = ["working", "needs_you", "pausing"].includes(kind);
  const pixels = Buffer.alloc(SIZE * SIZE * 4);
  for (let y = 0; y < SIZE; y++)
    for (let x = 0; x < SIZE; x++) {
      const far = Math.hypot(x - SIZE / 2 + 0.5, y - SIZE / 2 + 0.5);
      const bars = kind === "paused" && Math.abs(y - SIZE / 2) < 7 && Math.abs(Math.abs(x - SIZE / 2 + 0.5) - 4) < 2;
      const cover = far < 15 ? (far > 11.5 || (filled && far < 8) || bars ? 1 : 0.55) : 0;
      // A dark disc lies under it, so that it can be seen on a light taskbar too.
      const lit = cover === 1 ? 1 : 0;
      pixels.set([blue * lit, green * lit, red * lit, 255 * cover].map(Math.round), (y * SIZE + x) * 4);
    }
  return nativeImage.createFromBitmap(pixels, { width: SIZE, height: SIZE, scaleFactor: 2 });
}
