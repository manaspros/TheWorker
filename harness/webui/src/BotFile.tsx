/* A bot as a file, without keys or sign-ins. Opening one makes a bot that is off. */

import { useEffect, useState } from "react";
import { get, MOST_BYTES, post, type OpenedBot, type SavedBot } from "./api";
import { useSend } from "./hooks";
import { Problem, sentence } from "./words";

export function SaveBot({ botId }: { botId: string }) {
  const [saved, setSaved] = useState<{ name: string; address: string; left_out: string[] } | null>(null);
  const { send, busy, error } = useSend(() => {});
  useEffect(() => {
    if (!saved) return;
    return () => {
      URL.revokeObjectURL(saved.address);
    };
  }, [saved]);
  return (
    <section aria-label="Save as a file">
      <h3>Save this bot as a file</h3>
      <p className="muted">
        It has the name, what the bot should know, its services and which skills. It has no key, sign-in, member or
        record.
      </p>
      <button
        type="button"
        className="secondary"
        disabled={busy}
        onClick={() => {
          void send(() => get<SavedBot>(`/api/bots/${botId}/file`)).then((made) => {
            if (made)
              setSaved({
                name: made.name,
                address: URL.createObjectURL(new Blob([made.text], { type: "application/json" })),
                left_out: made.left_out,
              });
          });
        }}
      >
        Make the file
      </button>
      {saved && (
        <div role="status">
          <p>
            <a href={saved.address} download={saved.name}>
              Download {saved.name}
            </a>
          </p>
          {saved.left_out.length > 0 && (
            <>
              <p>Not in the file:</p>
              <ul>
                {saved.left_out.map((line) => (
                  <li key={line}>{sentence(line)}</li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
      <Problem text={error && sentence(error)} />
    </section>
  );
}

export function OpenBot({ onOpened }: { onOpened: () => void }) {
  const [opened, setOpened] = useState<OpenedBot | null>(null);
  const [large, setLarge] = useState<string | null>(null);
  const { send, busy, error } = useSend(onOpened);
  const open = (file: File) => {
    setOpened(null);
    setLarge(null);
    // The text is sent inside a request, which makes it a little larger than the file.
    const tooLarge = `${file.name} is too large for this page. Open it at the command line: worker bots open ${file.name}`;
    void send(async () => {
      const text = file.size > MOST_BYTES ? "" : await file.text();
      if (!text || new Blob([JSON.stringify({ text })]).size > MOST_BYTES) {
        setLarge(file.size === 0 ? `${file.name} is empty.` : tooLarge);
        return null;
      }
      return post<OpenedBot>("/api/bot-files", { text });
    }).then(setOpened);
  };
  return (
    <section aria-label="Open a bot from a file">
      <h2>Open a bot from a file</h2>
      <label>
        A file that was saved from a bot
        <input
          type="file"
          accept=".json,application/json"
          disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) open(file);
          }}
        />
      </label>
      <p className="muted">Nothing in it is run. The bot starts turned off, and you say yes to each part again.</p>
      <Problem text={large} />
      <Problem text={error && sentence(error)} />
      {opened && (
        <div role="status">
          <p>
            <strong>{opened.name} was made. It is off.</strong>
          </p>
          {opened.left_out.length > 0 && (
            <>
              <p>Left out:</p>
              <ul>
                {opened.left_out.map((line) => (
                  <li key={line}>{sentence(line)}</li>
                ))}
              </ul>
            </>
          )}
          <p>What comes next:</p>
          <ol>
            {opened.next.map((line) => (
              <li key={line}>{sentence(line)}</li>
            ))}
          </ol>
          <p>
            <a href={`#/bot/${opened.bot_id}`}>Go to {opened.name}</a>
          </p>
        </div>
      )}
    </section>
  );
}
