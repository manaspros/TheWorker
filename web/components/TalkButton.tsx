"use client";

import { useEffect, useRef, useState } from "react";
import { useLang } from "./Language";

const HELD_MS = 600;
const MAX_MS = 30_000;

/**
 * Hold to speak. A short tap also works (tap, speak, tap), for hands that cannot keep a finger
 * still and for keyboards.
 */
export function TalkButton({ busy, onAudio }: { busy: boolean; onAudio: (audio: Blob) => void }) {
  const { t } = useLang();
  const [mode, setMode] = useState<"idle" | "held" | "tapped">("idle");
  const [noMic, setNoMic] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const pressedAt = useRef(0);
  const down = useRef(false);
  const limit = useRef<ReturnType<typeof setTimeout>>(undefined);

  const stop = () => {
    clearTimeout(limit.current);
    down.current = false;
    if (recorder.current?.state === "recording") recorder.current.stop();
    recorder.current = null;
    setMode("idle");
  };

  const start = async () => {
    setNoMic(false);
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      down.current = false;
      setNoMic(true);
      setMode("idle");
      return;
    }
    const next = new MediaRecorder(stream);
    const chunks: Blob[] = [];
    next.ondataavailable = (event) => chunks.push(event.data);
    next.onstop = () => {
      stream.getTracks().forEach((track) => track.stop());
      const audio = new Blob(chunks, { type: next.mimeType });
      if (audio.size > 0) onAudio(audio);
    };
    recorder.current = next;
    next.start();
    limit.current = setTimeout(stop, MAX_MS);
    // The finger may have lifted while the permission question was open.
    if (!down.current) setMode("tapped");
  };

  useEffect(() => () => {
    clearTimeout(limit.current);
    if (recorder.current) {
      recorder.current.onstop = null;
      recorder.current.stream.getTracks().forEach((track) => track.stop());
    }
  }, []);

  const press = () => {
    if (busy) return;
    if (mode === "tapped") return stop();
    down.current = true;
    pressedAt.current = Date.now();
    setMode("held");
    void start();
  };

  const release = () => {
    if (!down.current) return;
    down.current = false;
    if (Date.now() - pressedAt.current < HELD_MS) setMode("tapped");
    else stop();
  };

  const label = busy ? t.tell.sending : mode === "held" ? t.tell.listening : mode === "tapped" ? t.tell.tapStop : t.tell.hold;

  return (
    <div className="talk">
      <button
        type="button"
        className="talk-button"
        data-testid="talk-button"
        data-mode={mode}
        aria-pressed={mode !== "idle"}
        aria-label={mode === "idle" ? t.tell.record : label}
        disabled={busy}
        onPointerDown={(event) => {
          event.currentTarget.setPointerCapture(event.pointerId);
          press();
        }}
        onPointerUp={release}
        onPointerCancel={stop}
        onContextMenu={(event) => event.preventDefault()}
        onClick={(event) => {
          // Keyboard and switch users arrive here without pointer events.
          if (event.detail !== 0) return;
          if (mode === "idle") {
            press();
            release();
          } else stop();
        }}
      >
        <span aria-live="polite">{label}</span>
      </button>
      <p className="soft">{noMic ? <span role="alert" data-testid="no-mic">{t.tell.noMic}</span> : t.tell.holdHelp}</p>
    </div>
  );
}
