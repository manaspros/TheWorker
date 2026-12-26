/* The switch for code mode, under "How it works". The server says where it is not possible. */

import { get, post } from "./api";
import { useLoad, useSend } from "./hooks";
import { Problem } from "./words";

export function CodeMode({ botId }: { botId: string }) {
  const path = `/api/bots/${botId}/code-mode`;
  const loaded = useLoad(`code-mode:${botId}`, () => get<{ on: boolean; possible: boolean; why: string | null }>(path));
  const { send, busy, error } = useSend(loaded.reload);
  const on = loaded.data?.on;
  // A hosted server refuses the question itself. A test that fails when it is turned on is a reason too.
  const impossible = loaded.error ?? (loaded.data?.possible === false ? loaded.data.why : on === false ? error : null);
  return (
    <section aria-label="Code mode">
      <h3>Code mode</h3>
      <p className="muted">
        The bot writes a small program that calls its tools, and reads only what the program prints. This can help
        when it has many tools or gets long results. With few tools and short results it can send more and be
        slower.
      </p>
      {impossible ? (
        <p role="status">{impossible}</p>
      ) : (
        on !== undefined && (
          <>
            <label className="switch">
              <input
                type="checkbox"
                role="switch"
                checked={on}
                disabled={busy}
                onChange={() => { void send(() => post(path, { on: !on })); }}
              />
              Use code mode for this bot
            </label>
            <p className="muted">
              {on ? "A tool that asks first still asks before each call. Turning this off ends programs that wait." : ""}
            </p>
            <p role="status" className="muted">
              {busy ? "Trying a small program first…" : ""}
            </p>
            <Problem text={error} />
          </>
        )
      )}
    </section>
  );
}
