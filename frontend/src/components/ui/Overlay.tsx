import { X } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Button, focusRing } from "./Button";
import { Input } from "./Input";

function useOverlay(open: boolean, onClose: () => void) {
  const panelRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return undefined;
    const previous = document.activeElement as HTMLElement | null;
    const panel = panelRef.current;
    const focusable = panel?.querySelector<HTMLElement>("input:not([disabled]), select, textarea, button[data-autofocus]");
    (focusable ?? panel)?.focus();
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        onCloseRef.current();
      }
      if (event.key === "Tab" && panel) {
        const items = Array.from(panel.querySelectorAll<HTMLElement>("a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])"));
        if (!items.length) return;
        const first = items[0];
        const last = items[items.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", handleKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", handleKey);
      document.body.style.overflow = overflow;
      previous?.focus?.();
    };
  }, [open]);

  return panelRef;
}

type DrawerProps = {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  eyebrow?: string;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: "md" | "lg" | "xl";
};

const widths = { md: "max-w-lg", lg: "max-w-2xl", xl: "max-w-4xl" };

export function Drawer({ open, onClose, title, eyebrow, description, children, footer, width = "lg" }: DrawerProps) {
  const panelRef = useOverlay(open, onClose);
  const titleId = useId();
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-[2px]" onMouseDown={onClose}>
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`flex h-full w-full ${widths[width]} flex-col bg-white shadow-2xl outline-none dark:bg-[#0b1714]`}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-5 dark:border-white/10">
          <div className="min-w-0">
            {eyebrow ? <p className="text-[11px] font-bold uppercase tracking-[0.2em] text-emerald-700 dark:text-[#d8ff5f]">{eyebrow}</p> : null}
            <h2 id={titleId} className="mt-1 text-lg font-semibold text-slate-950 dark:text-white">{title}</h2>
            {description ? <p className="mt-1 text-sm text-slate-500 dark:text-zinc-400">{description}</p> : null}
          </div>
          <button onClick={onClose} aria-label="Close" className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-white/10 dark:text-zinc-300 dark:hover:bg-white/15 ${focusRing}`}>
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
        {footer ? <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 px-6 py-4 dark:border-white/10">{footer}</div> : null}
      </div>
    </div>
  );
}

type ModalProps = {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  tone?: "default" | "danger";
};

export function Modal({ open, onClose, title, description, children, footer, tone = "default" }: ModalProps) {
  const panelRef = useOverlay(open, onClose);
  const titleId = useId();
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[60] grid place-items-center bg-slate-950/55 p-4 backdrop-blur-[2px]" onMouseDown={onClose}>
      <div
        ref={panelRef}
        role={tone === "danger" ? "alertdialog" : "dialog"}
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="w-full max-w-md rounded-2xl bg-white shadow-2xl outline-none dark:bg-[#0d1b18] dark:ring-1 dark:ring-white/10"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="px-6 pt-6">
          <h2 id={titleId} className="text-base font-semibold text-slate-950 dark:text-white">{title}</h2>
          {description ? <div className="mt-2 text-sm leading-6 text-slate-500 dark:text-zinc-400">{description}</div> : null}
        </div>
        {children ? <div className="px-6 pt-4">{children}</div> : null}
        <div className="mt-6 flex flex-wrap justify-end gap-2 rounded-b-2xl border-t border-slate-200 bg-slate-50 px-6 py-4 dark:border-white/10 dark:bg-white/[0.03]">{footer}</div>
      </div>
    </div>
  );
}

type ConfirmDialogProps = {
  open: boolean;
  title: string;
  /** The record being acted on, shown prominently so users know what they confirm. */
  subject?: string;
  description?: ReactNode;
  confirmLabel?: string;
  /** When set, the user must type this text to enable the action. */
  requireText?: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

export function ConfirmDialog({ open, title, subject, description, confirmLabel = "Delete", requireText, busy, onConfirm, onCancel }: ConfirmDialogProps) {
  const [typed, setTyped] = useState("");
  useEffect(() => {
    if (open) setTyped("");
  }, [open]);
  const blocked = requireText ? typed !== requireText : false;
  return (
    <Modal
      open={open}
      onClose={onCancel}
      tone="danger"
      title={title}
      description={
        <>
          {subject ? <span className="mb-2 block rounded-lg bg-slate-100 px-3 py-2 font-mono text-xs text-slate-800 dark:bg-white/10 dark:text-zinc-100">{subject}</span> : null}
          {description ?? "This cannot be undone."}
        </>
      }
      footer={
        <>
          <Button variant="secondary" onClick={onCancel} data-autofocus>Cancel</Button>
          <Button variant="danger" onClick={onConfirm} loading={busy} disabled={blocked}>{confirmLabel}</Button>
        </>
      }
    >
      {requireText ? <Input label={`Type ${requireText} to confirm`} value={typed} onChange={(event) => setTyped(event.target.value)} autoComplete="off" /> : null}
    </Modal>
  );
}
