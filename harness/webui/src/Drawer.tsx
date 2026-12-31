import { useEffect, useRef, type ReactNode } from "react";

/** A sheet from a side on narrow screens. The native dialog traps focus, closes on Escape and gives
    the focus back to the button that opened it. */
export function Drawer({
  open,
  side,
  label,
  onClose,
  children,
  closeLabel = "Close",
  focus,
}: {
  open: boolean;
  side: "left" | "bottom";
  label: string;
  onClose: () => void;
  children: ReactNode;
  closeLabel?: string;
  /** What gets the focus when it opens. */
  focus?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      if (focus) dialog.querySelector<HTMLElement>(focus)?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open, focus]);
  return (
    <dialog
      ref={ref}
      className={`drawer ${side}`}
      aria-label={label}
      // The browser tells of a close a moment later. If it was opened again since then, it stays open.
      onCancel={(event) => {
        if (event.target !== ref.current) return;
        event.preventDefault();
        onClose();
      }}
      onClose={() => {
        if (!ref.current?.open) onClose();
      }}
      onClick={(event) => {
        if (event.target === ref.current) onClose();
      }}
    >
      {open && (
        <div className="drawer-body">
          <button type="button" className="close" onClick={onClose}>
            {closeLabel}
          </button>
          {children}
        </div>
      )}
    </dialog>
  );
}
