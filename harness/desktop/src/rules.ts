/** What a page may do. Pure functions, so that every rule has a test. */

export type Way = "stay" | "browser" | "refuse";

function parsed(address: string): URL | null {
  try {
    return new URL(address);
  } catch {
    return null;
  }
}

/** Where a link leads: on in our window, to the normal browser, or nowhere. */
export function wayFor(address: string, base: string): Way {
  const url = parsed(address);
  if (!url) return "refuse";
  // "http://127.0.0.1:8865@evil.example/" has another origin, so it is not "stay".
  if (url.origin === new URL(base).origin && !url.username && !url.password) return "stay";
  return url.protocol === "https:" || url.protocol === "http:" ? "browser" : "refuse";
}

/** The page loads things from the local server only. */
export function mayLoad(address: string, base: string): boolean {
  const url = parsed(address);
  if (!url) return false;
  if (url.protocol === "data:" || url.protocol === "blob:" || url.protocol === "devtools:") return true;
  return url.origin === new URL(base).origin;
}

/** A file that the page of the server made itself. Its address names the page that made it. */
export function maySave(address: string, base: string): boolean {
  const url = parsed(address);
  return url?.protocol === "blob:" && url.origin === new URL(base).origin;
}

/** Copying a link is the only permission that the page uses. */
export function mayUse(permission: string, asking: string, base: string): boolean {
  return permission === "clipboard-sanitized-write" && parsed(asking)?.origin === new URL(base).origin;
}

/** Only the top page of the expected address may call the app. A frame inside it may not. */
export function mayCall(sender: { url: string; top: boolean } | null, base: string): boolean {
  if (!sender?.top) return false;
  const [from, to] = [parsed(sender.url), new URL(base)];
  // app://computer has the origin "null" in Node, so the parts are compared.
  return from !== null && from.protocol === to.protocol && from.host === to.host;
}

export interface Link {
  port: number;
  token: string;
}

/** The link that `worker up` prints. Any other address is refused. */
export function readLink(text: string): Link | null {
  const found = /^http:\/\/127\.0\.0\.1:(\d{1,5})\/#token=([\w-]{20,200})$/.exec(text.trim());
  const port = Number(found?.[1]);
  return found?.[2] && port > 0 && port < 65536 ? { port, token: found[2] } : null;
}
