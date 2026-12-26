/** Starting after the person signs in to the computer. The system's part comes from outside, so tests use a fake. */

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
