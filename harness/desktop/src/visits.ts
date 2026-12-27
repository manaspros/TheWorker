/** The list of places: which there are, where the person is, and what has to be true before one opens. */
import { session } from "electron";
import { randomUUID } from "node:crypto";
import { HERE, inWords, judge, MOST_PLACES, readAddress, readName, type Place } from "./places.js";
import type { PlacesView } from "./view.js";
import { storageOf, type Window } from "./window.js";

const WAIT_MS = 15_000;
const MOST_BYTES = 10_000;

/** Asks an address what it is. Nothing is sent along, and nothing of it is kept. null: it fits. */
export async function check(address: string): Promise<string | null> {
  try {
    // Chromium's own network, so that proxies and certificates count as they do for the page.
    const answer = await session.fromPartition("check").fetch(`${address}api/about`, {
      credentials: "omit", redirect: "error", cache: "no-store", signal: AbortSignal.timeout(WAIT_MS),
    });
    let body = "";
    const text = new TextDecoder();
    for await (const part of answer.body ?? []) {
      body += text.decode(part as Uint8Array, { stream: true });
      if (body.length > MOST_BYTES) break; // it is judged as it is, and that is not ours
    }
    return judge(answer.status, body);
  } catch (error) {
    return inWords(error);
  }
}

export interface Kept {
  places: Place[];
  at: string;
}

export class Visits {
  readonly #kept: Kept;
  readonly #save: () => void;
  readonly #draw: () => void;
  readonly #window: () => Window | null;
  panel: PlacesView["panel"] = null;
  #busy = false;
  #problem: string | null = null;
  #turn = 0; // a later choice of the person makes the answer to an earlier one worthless

  constructor(kept: Kept, save: () => void, draw: () => void, window: () => Window | null) {
    this.#kept = kept;
    this.#save = save;
    this.#draw = draw;
    this.#window = window;
    if (!kept.places.some((p) => p.id === kept.at)) kept.at = HERE;
  }

  get at(): string {
    return this.#kept.at;
  }
  get list(): readonly Place[] {
    return this.#kept.places;
  }
  #find(id: unknown): Place | undefined {
    return this.#kept.places.find((p) => p.id === id);
  }

  view(): PlacesView {
    const list = this.#kept.places.map(({ id, name, address }) => ({ id, name, address: new URL(address).host }));
    return { list: [{ id: HERE, name: "This computer", address: "" }, ...list], at: this.at, panel: this.panel, busy: this.#busy, problem: this.#problem };
  }

  #now(busy: boolean, problem: string | null = null): number {
    this.#busy = busy;
    this.#problem = problem;
    this.#draw();
    return ++this.#turn;
  }

  /** Goes to a place. A server is asked again each time its page is opened, because it may have changed. */
  async go(id: unknown): Promise<void> {
    const place = this.#find(id);
    if (!place && id !== HERE) return;
    this.#kept.at = place?.id ?? HERE;
    this.panel = null;
    this.#save();
    const window = this.#window();
    if (!place || !window) return void this.#now(false);
    const turn = this.#now(true);
    let problem = await check(place.address);
    if (problem) window.leave(place); // the page that was open before is not of what answers there now
    else if (this.#turn === turn) problem = await window.visit(place);
    if (this.#turn === turn) this.#now(false, problem);
  }

  lost(place: Place, why: string): void {
    if (place.id === this.at) this.#now(false, why);
  }

  show(panel: unknown): void {
    if (panel !== null && panel !== "add" && panel !== "manage") return;
    if (panel === "manage" && this.at === HERE) return;
    const from = this.panel;
    this.panel = panel;
    // What stood there belongs to the form, or to the page that has to be tried again.
    if (from === "add" && panel === null && this.at !== HERE) return void this.go(this.at);
    if (panel === "add") this.#now(false);
    else this.#draw();
  }

  async add(text: unknown, name: unknown): Promise<void> {
    if (typeof text !== "string" || typeof name !== "string" || this.#busy || this.panel !== "add") return;
    const read = readAddress(text);
    if ("problem" in read) return void this.#now(false, read.problem);
    const known = this.#kept.places.find((p) => p.address === read.address);
    if (known) return this.go(known.id);
    if (this.#kept.places.length >= MOST_PLACES) return void this.#now(false, `This app keeps at most ${MOST_PLACES} servers. Remove one first.`);
    const turn = this.#now(true);
    const problem = await check(read.address);
    if (this.#turn !== turn) return; // the person went somewhere else meanwhile
    if (problem) return void this.#now(false, problem);
    const place: Place = { id: randomUUID(), name: readName(name, read.address), address: read.address };
    this.#kept.places.push(place);
    return this.go(place.id);
  }

  rename(id: unknown, name: unknown): void {
    const place = this.#find(id);
    if (!place || typeof name !== "string") return;
    place.name = readName(name, place.address);
    this.#save();
    this.#draw();
  }

  /** Signs out, and forgets the server and all that its page kept here. Nothing on the server is deleted. */
  async remove(id: unknown): Promise<void> {
    const place = this.#find(id);
    if (!place) return;
    this.#kept.places.splice(this.#kept.places.indexOf(place), 1);
    this.#window()?.leave(place);
    if (this.at === place.id) await this.go(HERE);
    this.#save();
    this.#draw();
    const kept = session.fromPartition(storageOf(place));
    // If the server does not hear it, the sign-in there ends by itself after some days. Here it is gone at once.
    await kept.fetch(`${place.address}api/logout`, { method: "POST", body: "{}", headers: { "content-type": "application/json", "x-worker": "1" }, redirect: "error", signal: AbortSignal.timeout(4_000) }).catch(() => undefined);
    await kept.clearStorageData();
    await kept.clearCache();
    await kept.clearAuthCache();
    await kept.closeAllConnections();
  }
}
