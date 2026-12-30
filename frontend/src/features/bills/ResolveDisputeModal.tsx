import { useEffect, useState } from "react";
import { Button } from "../../components/ui/Button";
import { NumberInput, Textarea } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Overlay";
import { useToast } from "../../context/ToastContext";
import { api } from "../../lib/api";
import { formatCurrency } from "../../lib/format";
import type { BillSummary, DisputeOutcome } from "../../types";

const outcomes: Array<{ id: DisputeOutcome; title: string; text: string }> = [
  { id: "credit_note", title: "Credit note received", text: "Carrier agreed to a lower amount. The bill is approved at the corrected value." },
  { id: "withdrawn", title: "Invoice withdrawn", text: "Carrier cancelled the invoice. Nothing is payable; the bill is rejected." },
  { id: "upheld", title: "Carrier upheld", text: "On review the carrier was right. The bill is approved in full." },
];

export function ResolveDisputeModal({ bill, onClose, onResolved }: { bill: BillSummary | null; onClose: () => void; onResolved: () => void }) {
  const { showToast } = useToast();
  const [outcome, setOutcome] = useState<DisputeOutcome>("credit_note");
  const [amount, setAmount] = useState<number | null>(null);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (bill) {
      setOutcome("credit_note");
      setAmount(bill.payable_amount && bill.payable_amount < bill.total_amount ? bill.payable_amount : null);
      setNotes("");
    }
  }, [bill?.id]);

  if (!bill) return null;
  const amountError =
    outcome === "credit_note" && (amount == null || amount <= 0 || amount >= bill.total_amount)
      ? `Enter the corrected amount, below ${formatCurrency(bill.total_amount, true)}.`
      : null;

  async function submit() {
    if (!bill || amountError) return;
    setBusy(true);
    try {
      await api.resolveDispute(bill.id, outcome, outcome === "credit_note" ? amount : null, notes.trim());
      showToast(`Dispute on ${bill.bill_number} resolved.`, "success");
      onResolved();
      onClose();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not resolve the dispute.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={`Resolve dispute · ${bill.bill_number}`}
      description={`${bill.carrier_name} billed ${formatCurrency(bill.total_amount, true)}.`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button onClick={submit} loading={busy} disabled={Boolean(amountError)}>Record resolution</Button>
        </>
      }
    >
      <div className="grid gap-4">
        <div role="radiogroup" className="grid gap-2">
          {outcomes.map((item) => (
            <label key={item.id} className={`flex cursor-pointer gap-3 rounded-xl border p-3 transition ${outcome === item.id ? "border-emerald-500 bg-emerald-50/60 dark:border-accent/50 dark:bg-white/[0.04]" : "border-slate-200 hover:border-slate-300 dark:border-white/10"}`}>
              <input type="radio" name="outcome" className="mt-1 accent-emerald-600" checked={outcome === item.id} onChange={() => setOutcome(item.id)} />
              <span>
                <span className="block text-sm font-semibold">{item.title}</span>
                <span className="block text-xs leading-5 text-slate-500 dark:text-zinc-400">{item.text}</span>
              </span>
            </label>
          ))}
        </div>
        {outcome === "credit_note" ? (
          <NumberInput
            label="Corrected payable amount (₹)"
            required
            min="0"
            step="0.01"
            value={amount}
            onValueChange={setAmount}
            error={amount != null ? amountError : null}
            hint={amount != null && !amountError ? `${amount === bill.payable_amount ? "The amount the audit supports. " : ""}Recovers ${formatCurrency(bill.total_amount - amount, true)}.` : undefined}
          />
        ) : null}
        <Textarea label="Notes" value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="Credit note number, email reference, who agreed…" />
      </div>
    </Modal>
  );
}
