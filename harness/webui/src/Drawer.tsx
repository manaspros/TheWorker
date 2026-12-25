import { useEffect, useRef, type ReactNode } from "react";

/** A side sheet on narrow screens. The native dialog traps focus, closes on Escape and gives the
    focus back to the button that opened it. */
export function Drawer({
  open,
  side,
  label,
  onClose,
  children,
}: {
  open: boolean;
  side: "left" | "right";
  label: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      className={`drawer ${side}`}
      aria-label={label}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === ref.current) onClose();
      }}
    >
      {open && (
        <div className="drawer-body">
          <button type="button" className="quiet close" onClick={onClose}>
            Close
          </button>
          {children}
        </div>
      )}
    </dialog>
  );
}
