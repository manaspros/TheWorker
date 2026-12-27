/** The servers that the person has added: what counts as an address, a name and a server of ours. Pure functions. */

/** The place that is always there. */
export const HERE = "here";
export const MOST_PLACES = 12;

export interface Place {
  /** Made by the app. Also the name of the storage of this place, so it is never used again. */
  id: string;
  name: string;
  /** Scheme, host and port, with a slash at the end. */
  address: string;
}

/** What `web/about.py` calls `speaks`: the servers that this app can show. */
export const SPEAKS = { oldest: 1, newest: 1 };

const LOCAL = /^(localhost|127\.0\.0\.1|\[::1\])$/;

export function readAddress(text: string): { address: string } | { problem: string } {
  const given = text.trim();
  if (!given) return { problem: "Write the address of the server, such as https://worker.example.com" };
  if (/#token=/.test(given)) return { problem: "This is the link of a worker that runs in a terminal on this computer. Its place is in the Settings of “This computer”, under Advanced." };
  let url: URL;
  try {
    if (given.length > 300) throw new Error("too long");
    // "worker.example.com:8443" would otherwise be read as a scheme.
    url = new URL(/^[a-z][a-z0-9+.-]*:(?!\d)/i.test(given) ? given : `https://${given}`);
  } catch {
    return { problem: "This is not an address. It looks like https://worker.example.com" };
  }
  if (url.username || url.password) return { problem: "Leave the name or a password out of the address. You sign in on the page of the server." };
  if (url.protocol === "https:" || (url.protocol === "http:" && LOCAL.test(url.hostname))) return { address: `${url.origin}/` };
  return { problem: url.protocol === "http:" ? "Use an address with https. Without it, everybody on the way can read your sign-in." : "This is not the address of a server. It looks like https://worker.example.com" };
}

const hostOf = (address: string) => new URL(address).host;

/** Only a label. The address stands beside it, because anybody can choose any name. */
export function readName(text: string, address: string): string {
  const name = text.replace(/\p{Cf}/gu, "").replace(/[\s\p{Cc}]+/gu, " ").trim().slice(0, 40).trim();
  return !name || name.toLowerCase() === "this computer" ? hostOf(address).slice(0, 60) : name;
}

/** Why the answer of `api/about` is not good enough. null: it is a server that this app can show. */
export function judge(status: number, body: string): string | null {
  const other = "Something answers at this address, but it is not a TheWorker server, or one that is much too old.";
  let said: { what?: unknown; speaks?: unknown; hosted?: unknown } | null;
  try {
    said = JSON.parse(body) as typeof said;
  } catch {
    return other;
  }
  if (status !== 200 || said?.what !== "theworker" || typeof said.speaks !== "number") return other;
  if (said.speaks > SPEAKS.newest) return "This server is newer than this app. Update the app, then add it again.";
  if (said.speaks < SPEAKS.oldest) return "This server is too old for this app. Ask the person who runs it to update it.";
  if (said.hosted !== true) return "This is a worker for one person on its own computer. Only a server with accounts can be added here.";
  return null;
}

/** An error of the network, for a person. */
export function inWords(error: unknown): string {
  const said = error instanceof Error ? `${error.name} ${error.message}` : String(error);
  if (/ERR_CERT_|ERR_SSL_PINNED/.test(said)) return "The certificate of this server is not in order, so it could be somebody else. It is not opened, and this app has no way around that. Tell the person who runs the server.";
  if (/ERR_SSL_|ERR_BAD_SSL/.test(said)) return "No safe connection to this server is possible. Check the address, or ask the person who runs it.";
  if (/ERR_NAME_|ERR_INTERNET_DISCONNECTED|ERR_ADDRESS_/.test(said)) return "There is no server with this name, or this computer is not online. Check the spelling.";
  if (/redirect/i.test(said)) return "This address sends you on to another one. Use the address where the server really is.";
  if (/ERR_CONNECTION_|ERR_EMPTY|TIMED_OUT|TimeoutError/.test(said)) return "Nothing answers at this address. The server may be off, or the address is wrong.";
  return "The connection did not work. Try it again in a moment.";
}

/** The list from the settings file. What does not hold is left out. */
export function readPlaces(kept: unknown): Place[] {
  const found = new Map<string, Place>();
  for (const one of Array.isArray(kept) ? (kept as Partial<Place>[]) : []) {
    if (!one || typeof one.id !== "string" || !/^[0-9a-f-]{36}$/.test(one.id) || typeof one.address !== "string") continue;
    const read = readAddress(one.address);
    if ("address" in read && read.address === one.address) found.set(one.id, { id: one.id, name: readName(String(one.name ?? ""), one.address), address: one.address });
  }
  return [...found.values()].slice(0, MOST_PLACES);
}
