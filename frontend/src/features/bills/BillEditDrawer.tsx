import { Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "../../components/ui/Button";
import { Drawer } from "../../components/ui/Overlay";
import { useToast } from "../../context/ToastContext";
import { api } from "../../lib/api";
import type { Bill } from "../../types";
import { BillForm, billFormFrom, toBillInput, validateBillForm, type BillFormErrors, type BillFormState } from "./BillForm";

export const EDITABLE_STATUSES = ["awaiting_review", "disputed", "rejected", "failed"];

export function BillEditDrawer({ bill, onClose, onSaved }: { bill: Bill | null; onClose: () => void; onSaved: (bill: Bill) => void }) {
  const { showToast } = useToast();
  const [form, setForm] = useState<BillFormState | null>(null);
  const [errors, setErrors] = useState<BillFormErrors>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (bill) {
      setForm(billFormFrom(bill));
      setErrors({});
    }
  }, [bill?.id]);

  async function save() {
    if (!bill || !form) return;
    const nextErrors = validateBillForm(form);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length) return;
    setBusy(true);
    try {
      const { bill_number: _number, ...patch } = toBillInput(form, bill.lines.length > 1);
      const saved = await api.updateBill(bill.id, patch);
      showToast(`${bill.bill_number} updated and queued for re-audit.`, "success");
      onSaved(saved);
      onClose();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the bill.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      open={Boolean(bill && form)}
      onClose={onClose}
      eyebrow="Correct invoice"
      title={bill ? `Edit ${bill.bill_number}` : ""}
      description="Fix data-entry mistakes or apply the carrier's revised invoice. Saving re-runs the full audit and records the change."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button onClick={save} loading={busy} icon={<Save className="h-4 w-4" />}>Save and re-audit</Button>
        </>
      }
    >
      {bill && form ? <BillForm key={bill.id} value={form} onChange={setForm} errors={errors} lockIdentity /> : null}
    </Drawer>
  );
}
