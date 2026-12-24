// CONTRACTS.md leaves a few shapes open. They are read in one place, and anything unreadable is
// reported as such instead of being guessed at.

import type { Approval, FilingPayload, SkillBody } from "./types.ts";

export type ApprovalView = "pending" | "expired" | "declined" | "used";

export function approvalState(approval: Approval): ApprovalView {
  const status = approval.status.toUpperCase();
  if (status === "PENDING") return "pending";
  if (status.includes("EXPIR")) return "expired";
  if (status.includes("DEN")) return "declined";
  return "used";
}

const isPayload = (value: unknown): value is FilingPayload =>
  typeof value === "object" && value !== null && "fields" in value && "task" in value && "attachments" in value;

const isSkill = (value: unknown): value is SkillBody =>
  typeof value === "object" && value !== null && "checks" in value && "skill_id" in value;

const part = (value: unknown, key: string): unknown => (value as Record<string, unknown> | null)?.[key];

/** Milliseconds until `expires`, or null when none. Without the agent's `now`, the device's clock. */
export function timeLeft(expires: string, agentNow: string | undefined, elapsed: number, deviceNow: number): number | null {
  const left = Date.parse(expires) - (agentNow ? Date.parse(agentNow) + elapsed : deviceNow);
  return left > 0 ? left : null;
}

/** The filing sent before this one: the newest yes for the same case that was used. */
export function previousFiling(all: Approval[], current: Approval): FilingPayload | null {
  const sent = all
    .filter((a) => a.case_id === current.case_id && a.approval_id !== current.approval_id && !a.skill_id)
    .filter((a) => a.status.toUpperCase() === "CONSUMED")
    .sort((a, b) => b.expires_at.localeCompare(a.expires_at))[0];
  return sent ? previewPayload(sent.preview) : null;
}

/** A preview is the payload, bare or under `payload`. */
export function previewPayload(preview: unknown): FilingPayload | null {
  return [preview, part(preview, "payload")].find(isPayload) ?? null;
}

export function previewSkill(preview: unknown): SkillBody | null {
  return [preview, part(preview, "skill"), part(part(preview, "skill"), "skill")].find(isSkill) ?? null;
}

export function versionList(versions: unknown[]): { version: number; status: string | null }[] {
  return versions.flatMap((item) => {
    const version = typeof item === "number" ? item : (part(item, "version") ?? part(part(item, "skill"), "version"));
    const status = part(item, "status");
    return typeof version === "number" ? [{ version, status: typeof status === "string" ? status : null }] : [];
  });
}
