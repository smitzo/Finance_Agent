import { useState, type ReactNode } from "react";
import { Button } from "../../components/ui/Button";
import { Textarea } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Overlay";
import { useToast } from "../../context/ToastContext";
import type { BulkResult } from "../../lib/api";

export type BulkActionSpec = {
  /** Verb for the button and toast, e.g. "Approve". */
  label: string;
  /** Past tense for the result, e.g. "approved". */
  done: string;
  run: (ids: string[], notes: string) => Promise<BulkResult>;
  /** Destructive actions get a red confirm button. */
  danger?: boolean;
  /** Ask for an optional note that is stored with each decision. */
  withNotes?: boolean;
  description?: ReactNode;
};

/** Confirm, run and summarise one bulk action over the selected ids. */
export function useBulkAction(onDone: (result: BulkResult) => void) {
  const { showToast } = useToast();
  const [pending, setPending] = useState<{ spec: BulkActionSpec; ids: string[] } | null>(null);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);

  function request(spec: BulkActionSpec, ids: string[]) {
    setNotes("");
    setPending({ spec, ids });
  }

  async function confirm() {
    if (!pending) return;
    setBusy(true);
    try {
      const result = await pending.spec.run(pending.ids, notes.trim());
      const firstError = result.items.find((item) => !item.ok)?.error;
      if (result.failed === 0) {
        showToast(`${result.succeeded} ${plural(result.succeeded)} ${pending.spec.done}.`, "success");
      } else {
        showToast(
          `${result.succeeded} ${pending.spec.done}, ${result.failed} skipped${firstError ? `: ${firstError}` : ""}`,
          result.succeeded ? "info" : "error",
        );
      }
      setPending(null);
      onDone(result);
    } catch (err) {
      showToast(err instanceof Error ? err.message : `${pending.spec.label} failed.`, "error");
    } finally {
      setBusy(false);
    }
  }

  const count = pending?.ids.length ?? 0;
  const dialog = (
    <Modal
      open={Boolean(pending)}
      onClose={() => (busy ? undefined : setPending(null))}
      tone={pending?.spec.danger ? "danger" : "default"}
      title={pending ? `${pending.spec.label} ${count} ${plural(count)}?` : ""}
      description={pending?.spec.description ?? "Items that cannot take this action are skipped and listed afterwards."}
      footer={
        <>
          <Button variant="secondary" onClick={() => setPending(null)} disabled={busy} data-autofocus>Cancel</Button>
          <Button variant={pending?.spec.danger ? "danger" : "primary"} onClick={confirm} loading={busy}>
            {pending?.spec.label} {count}
          </Button>
        </>
      }
    >
      {pending?.spec.withNotes ? (
        <Textarea label="Note (optional)" rows={3} maxLength={4000} value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="Stored with each decision in the audit trail" />
      ) : null}
    </Modal>
  );
  return { request, dialog, busy };
}

function plural(count: number) {
  return count === 1 ? "item" : "items";
}
