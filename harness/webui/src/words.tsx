/* Small pieces that the parts of the bot page share. */

import type { Mode } from "./api";

export const MODES: [Mode, string, string][] = [
  ["shared", "The bot's account", "An admin signs in once. Everybody who uses this bot acts with that account."],
  [
    "per_person",
    "Each person's own account",
    "Everybody signs in themselves. A call only ever uses the account of the person who asked.",
  ],
];

export const Problem = ({ text }: { text: string | null }) =>
  text ? (
    <p className="error" role="alert">
      {text}
    </p>
  ) : null;

/** Some of the server's sentences start small. A name such as my-skill at the start stays as it is. */
export const sentence = (text: string) => (/^[a-z]+[ ,.:]/.test(text) ? text.charAt(0).toUpperCase() + text.slice(1) : text);
