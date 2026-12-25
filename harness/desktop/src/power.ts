/** Keeping awake and starting at login. Both get the system's part from outside, so tests use a fake. */

export interface Blocker {
  start(type: "prevent-app-suspension"): number;
  stop(id: number): void;
}

/** The screen may still turn off. A closed lid or an empty battery still wins. */
export class Awake {
  #id: number | null = null;
  readonly #blocker: Blocker;
  constructor(blocker: Blocker) {
    this.#blocker = blocker;
  }

  get on(): boolean {
    return this.#id !== null;
  }

  update(wanted: boolean, due: boolean): void {
    const should = wanted && due;
    if (should && this.#id === null) this.#id = this.#blocker.start("prevent-app-suspension");
    if (!should && this.#id !== null) {
      this.#blocker.stop(this.#id);
      this.#id = null;
    }
  }
}

export interface LoginItems {
  setLoginItemSettings(settings: { openAtLogin: boolean; args: string[] }): void;
  getLoginItemSettings(options: { args: string[] }): { openAtLogin: boolean };
}

const HIDDEN = ["--hidden"];

/** Starts the app in the tray at login. The tray then starts the harness. */
export function startAtLogin(items: LoginItems, on: boolean, before: string[] = []): boolean {
  const args = [...before, ...HIDDEN]; // a development build needs its folder first
  items.setLoginItemSettings({ openAtLogin: on, args });
  return items.getLoginItemSettings({ args }).openAtLogin;
}
