/** What a page may do. Pure functions, so that every rule has a test. */

export type Way = "stay" | "browser" | "refuse";

function parsed(address: string): URL | null {
  try {
    return new URL(address);
  } catch {
    return null;
  }
}

/** A name or number that always means this computer. A name of somebody that leads here cannot be told. */
const isHere = (host: string) => /^(127\.\d+\.\d+\.\d+|0\.0\.0\.0|(.+\.)?localhost\.?|\[::1?\]|\[::ffff:(7f[0-9a-f]{2}:[0-9a-f]+|0:0)\])$/.test(host);

/**
 * Where a link leads: on in our window, to the normal browser, or nowhere. `remote`: the page comes
 * from a server that the person added, so it may not name a port of this computer.
 */
export function wayFor(address: string, base: string, remote = false): Way {
  const url = parsed(address);
  if (!url) return "refuse";
  // "http://127.0.0.1:8865@evil.example/" has another origin, so it is not "stay".
  if (url.origin === new URL(base).origin && !url.username && !url.password) return "stay";
  if (remote && isHere(url.hostname)) return "refuse";
  return url.protocol === "https:" || url.protocol === "http:" ? "browser" : "refuse";
}

/** A page loads things from its own server only. */
export function mayLoad(address: string, base: string): boolean {
  const url = parsed(address);
  if (!url) return false;
  if (url.protocol === "data:" || url.protocol === "blob:" || url.protocol === "devtools:") return true;
  return url.origin === new URL(base).origin;
}

/** A file that the page made itself. Its address names the page that made it. With `name`, only a plain file. */
export function maySave(address: string, base: string, name?: string): boolean {
  const url = parsed(address);
  if (name !== undefined && !/.\.(json|md|txt|csv|ics)$/i.test(name)) return false;
  return url?.protocol === "blob:" && url.origin === new URL(base).origin;
}

/**
 * What a page from a server may do only when the person has just pressed something in it: one thing for
 * each press. So a page cannot open browser windows or fill the clipboard by itself.
 */
export class Touch {
  readonly #clock: () => number;
  #at: number | null = null;
  #seen = true;
  constructor(clock: () => number = Date.now) {
    this.#clock = clock;
  }
  now(): void {
    if (this.#seen) this.#at = this.#clock();
  }
  /** Whether the person sees the page. A press is over when they go to another place. */
  seen(is: boolean): void {
    this.#seen = is;
    this.#at = null;
  }
  take(): boolean {
    const fresh = this.#at !== null && this.#clock() - this.#at < 5_000;
    this.#at = null;
    return fresh;
  }
}

/**
 * A second policy only makes the first one stricter. It closes ways that `onBeforeRequest` may not see. No
 * workers: a service worker would answer for the server also after somebody has repaired it.
 */
export function withPolicy(headers: Record<string, string[]> | undefined): Record<string, string[]> {
  const name = Object.keys(headers ?? {}).find((n) => n.toLowerCase() === "content-security-policy") ?? "Content-Security-Policy";
  return { ...headers, [name]: [...(headers?.[name] ?? []), "connect-src 'self'; frame-src 'self'; object-src 'none'; worker-src 'none'"] };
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

const SCHEMES: Record<string, string> = { PROXY: "http", HTTPS: "https", SOCKS: "socks4", SOCKS4: "socks4", SOCKS5: "socks5" };

/**
 * The way out for the page of a server: to that server, and nowhere else. Calls (WebRTC) and early
 * connections are not seen by `onBeforeRequest`, and could otherwise reach a port of this computer. So
 * everything that is not the server goes to a proxy that does not exist. `found` is the proxy that this
 * computer uses for the address. If it needs one, everything goes there, and never to this computer.
 */
export function wayOut(address: string, found: string): { mode: "fixed_servers"; proxyRules: string; proxyBypassRules: string } {
  const proxies = found.split(";").flatMap((one) => {
    const [kind = "", host] = one.trim().split(/\s+/);
    const scheme = SCHEMES[kind.toUpperCase()];
    return scheme && host ? [`${scheme}://${host}`] : [];
  });
  if (proxies.length) return { mode: "fixed_servers", proxyRules: proxies.join(","), proxyBypassRules: "<-loopback>" };
  const url = new URL(address);
  const port = url.port || (url.protocol === "https:" ? "443" : "80");
  return { mode: "fixed_servers", proxyRules: "http://nobody.invalid:1", proxyBypassRules: `<-loopback>;${url.hostname}:${port}` };
}
