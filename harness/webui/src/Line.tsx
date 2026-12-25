/* The line: what happened, or what comes, one point each, oldest at the top. */

import { useCallback, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { brief } from "./time";

/** Old points are dim and new ones bright. */
export const brightness = (index: number, total: number) => (total < 2 ? 100 : Math.round(30 + (70 * index) / (total - 1)));

export function Point({
  kind,
  at,
  n = 100,
  sheet,
  current = false,
  onPick,
  children,
  as: Tag = "article",
  ...rest
}: {
  as?: "article" | "li";
  kind: string;
  at?: string | undefined;
  n?: number;
  /** The sheet that belongs to this point. */
  sheet?: string | undefined;
  current?: boolean;
  onPick?: (() => void) | undefined;
  children: ReactNode;
} & Omit<React.HTMLAttributes<HTMLElement>, "onClick">) {
  const { className = "", ...attributes } = rest;
  return (
    <Tag
      {...attributes}
      className={`e ${kind}${current ? " cur" : ""} ${className}`}
      style={{ "--n": `${String(n)}%` } as CSSProperties}
      data-sheet={sheet}
    >
      <time dateTime={at}>{at ? brief(at) : ""}</time>
      {kind.includes("rewind") && (
        <svg className="loop" viewBox="0 0 56 76" preserveAspectRatio="none" aria-hidden="true">
          <path d="M28 0C28 34 2 66 2 40C2 16 28 42 28 76" />
        </svg>
      )}
      {/* The words are the button for the keyboard. The point does the same for the mouse. */}
      <i className="dot" aria-hidden="true" onClick={onPick} />
      <div className="b">{children}</div>
    </Tag>
  );
}

export function Ref({ current, onPick, children }: { current: boolean; onPick: () => void; children: ReactNode }) {
  return (
    <button type="button" className="ref" aria-current={current || undefined} onClick={onPick}>
      <span>{children}</span>
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d="M4.2 4.4V3.3c0-.7.5-1.2 1.2-1.2h7.3c.7 0 1.2.5 1.2 1.2v6.3c0 .7-.5 1.2-1.2 1.2h-1" />
        <rect x="2.1" y="5.1" width="9.2" height="8.6" rx="1.3" />
      </svg>
    </button>
  );
}

const atEnd = (el: HTMLElement) => el.scrollHeight - el.scrollTop - el.clientHeight < 48;

/** A scrolling column that stays with the newest only while the person is at the end. */
export function Flow({ label, children }: { label: string; children: ReactNode }) {
  const flow = useRef<HTMLDivElement>(null);
  const column = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [away, setAway] = useState(false);
  const last = useRef(0);
  const scrolled = useCallback(() => {
    const el = flow.current;
    if (!el) return;
    // Only a move upwards leaves the newest. Text that arrives between two frames does not.
    if (atEnd(el)) stick.current = true;
    else if (el.scrollTop < last.current) stick.current = false;
    last.current = el.scrollTop;
    setAway(!stick.current);
  }, []);
  useEffect(() => {
    const el = flow.current;
    const content = column.current;
    if (!el || !content) return;
    const watch = new ResizeObserver(() => {
      if (stick.current) el.scrollTop = el.scrollHeight;
      else setAway(!atEnd(el));
    });
    watch.observe(content);
    watch.observe(el);
    return () => {
      watch.disconnect();
    };
  }, []);
  return (
    <>
      <div className="flow" ref={flow} onScroll={scrolled} tabIndex={0} role="region" aria-label={label}>
        <div className="column" ref={column}>
          {children}
        </div>
      </div>
      {away && (
        <button
          type="button"
          className="jump"
          aria-label="Go to the newest"
          title="Go to the newest"
          onClick={() => {
            stick.current = true;
            const el = flow.current;
            if (!el) return;
            el.scrollTop = el.scrollHeight;
            el.focus({ preventScroll: true });
          }}
        >
          <svg viewBox="0 0 20 20" aria-hidden="true">
            <path d="M10 4v11.5M4.8 10.4 10 15.6l5.2-5.2" />
          </svg>
        </button>
      )}
    </>
  );
}
