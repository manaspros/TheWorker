import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";

export type DeskRole = "clerk" | "officer";
export const SESSION_COOKIE = "tw_desk";

// On globalThis because Next may load this module once per route bundle.
const store = globalThis as typeof globalThis & { twSessionKey?: Buffer };
const key = (store.twSessionKey ??= randomBytes(32));

const mac = (role: string) => createHmac("sha256", key).update(role).digest("base64url");

export function signSession(role: DeskRole): string {
  return `${role}.${mac(role)}`;
}

export function readSession(value: string | undefined): DeskRole | null {
  const [role, tag] = value?.split(".") ?? [];
  if ((role !== "clerk" && role !== "officer") || !tag) return null;
  const given = Buffer.from(tag);
  const wanted = Buffer.from(mac(role));
  return given.length === wanted.length && timingSafeEqual(given, wanted) ? role : null;
}
