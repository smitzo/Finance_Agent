import { AlertTriangle, CheckCircle2, XCircle } from "lucide-react";
import { useState } from "react";
import { Button } from "../../components/ui/Button";
import { Textarea } from "../../components/ui/Input";
import { useToast } from "../../context/ToastContext";
import { api } from "../../lib/api";
import type { ReviewDecision } from "../../types";

const labels: Record<ReviewDecision, string> = { approve: "approved", dispute: "disputed", reject: "rejected" };

export function ReviewPanel({ billId, onDone }: { billId: string; onDone: () => void }) {
  const { showToast } = useToast();
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState<ReviewDecision | null>(null);
  const notesRequired = (decision: ReviewDecision) => decision !== "approve";

  async function decide(decision: ReviewDecision) {
    if (notesRequired(decision) && !notes.trim()) {
      showToast("Add a note explaining why before disputing or rejecting.", "error");
      return;
    }
    setBusy(decision);
    try {
      await api.review(billId, decision, notes.trim());
      showToast(`${billId} ${labels[decision]}. The audit is finishing in the background.`, "success");
      setNotes("");
      onDone();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Review could not be submitted.", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="grid gap-4">
      <Textarea label="Reviewer notes" hint="Saved to the audit trail with your name. Required to dispute or reject." value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="What did you verify, and why is this the right decision?" />
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="danger" loading={busy === "reject"} disabled={busy !== null} onClick={() => decide("reject")} icon={<XCircle className="h-4 w-4" />}>Reject</Button>
        <Button variant="secondary" loading={busy === "dispute"} disabled={busy !== null} onClick={() => decide("dispute")} icon={<AlertTriangle className="h-4 w-4" />}>Dispute with carrier</Button>
        <Button loading={busy === "approve"} disabled={busy !== null} onClick={() => decide("approve")} icon={<CheckCircle2 className="h-4 w-4" />}>Approve</Button>
      </div>
    </div>
  );
}
