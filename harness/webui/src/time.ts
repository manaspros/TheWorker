const clock = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
const weekday = new Intl.DateTimeFormat(undefined, { weekday: "long" });
const date = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" });
const dated = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric" });

const dayNumber = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86_400_000;

/** A moment in the reader's own words: "today 14:05", "tomorrow 09:00", "Monday 09:00". */
export function when(iso: string, now = new Date()): string {
  const at = new Date(iso);
  const days = dayNumber(at) - dayNumber(now);
  const time = clock.format(at);
  if (days === 0) return `today ${time}`;
  if (days === 1) return `tomorrow ${time}`;
  if (days === -1) return `yesterday ${time}`;
  if (days > 1 && days < 7) return `${weekday.format(at)} ${time}`;
  return `${(at.getFullYear() === now.getFullYear() ? date : dated).format(at)} ${time}`;
}

const day = new Intl.DateTimeFormat(undefined, { weekday: "short" });

/** The same moment in the narrow column beside the line. */
export function brief(iso: string, now = new Date()): string {
  const at = new Date(iso);
  const days = dayNumber(at) - dayNumber(now);
  // The column is narrow: a day and a time may take two lines, but the time itself stays whole.
  const time = clock.format(at).replace(/\s/g, "\u00a0");
  if (days === 0) return time;
  if (Math.abs(days) < 7) return `${day.format(at)} ${time}`;
  return date.format(at);
}

export const isDue = (iso: string, now = new Date()) => new Date(iso).getTime() <= now.getTime();

export function toInput(iso: string): string {
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

export const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
