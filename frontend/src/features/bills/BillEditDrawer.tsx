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
      setForm({
        ...billFormFrom({ carrier_id: bill.carrier_id, carrier_name: bill.carrier_name, bill_number: bill.bill_number, bill_date: bill.bill_date ?? undefined, shipment_reference: bill.shipment_reference ?? undefined, lane: bill.lane ?? undefined, billing_unit: bill.billing_unit ?? undefined }),
        billed_weight_kg: bill.billed_weight_kg,
        rate_per_kg: bill.rate_per_kg,
        base_charge: bill.base_charge,
        fuel_surcharge: bill.fuel_surcharge,
        extra_charges: bill.extra_charges ?? [],
        gst_amount: bill.gst_amount,
        total_amount: bill.total_amount,
      });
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
      const { bill_number: _number, ...patch } = toBillInput(form);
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
      {form ? <BillForm value={form} onChange={setForm} errors={errors} lockIdentity /> : null}
    </Drawer>
  );
}
