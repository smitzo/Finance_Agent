import { Ban, CheckCircle2, Gavel, Power, RotateCcw, Trash2, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { BulkBar } from "../../components/ui/BulkBar";
import { Button } from "../../components/ui/Button";
import { useAuth } from "../../context/AuthContext";
import { api, type BulkBillAction, type BulkResult } from "../../lib/api";
import type { Permission } from "../../lib/permissions";
import { useBulkAction, type BulkActionSpec } from "./useBulkAction";

const BILL_ACTIONS: Record<BulkBillAction, { permission: Permission; icon: ReactNode; spec: Omit<BulkActionSpec, "run"> }> = {
  approve: {
    permission: "bills:review",
    icon: <CheckCircle2 className="h-3.5 w-3.5" />,
    spec: { label: "Approve", done: "approved", withNotes: true, description: "Invoices waiting for review are approved for payment. Others are skipped and listed afterwards." },
  },
  approve_payable: {
    permission: "bills:review",
    icon: <CheckCircle2 className="h-3.5 w-3.5" />,
    spec: { label: "Approve payable part", done: "approved for the payable part", withNotes: true, description: "Invoices waiting for review are approved for the amount the audit supports; the rest stays unpaid. Invoices payable in full, or not at all, are skipped." },
  },
  dispute: {
    permission: "bills:review",
    icon: <Gavel className="h-3.5 w-3.5" />,
    spec: { label: "Dispute", done: "disputed", withNotes: true, description: "Invoices waiting for review are disputed with the carrier. Others are skipped." },
  },
  reject: {
    permission: "bills:review",
    icon: <XCircle className="h-3.5 w-3.5" />,
    spec: { label: "Reject", done: "rejected", withNotes: true, danger: true, description: "Invoices waiting for review are rejected. Others are skipped." },
  },
  reaudit: {
    permission: "bills:reaudit",
    icon: <RotateCcw className="h-3.5 w-3.5" />,
    spec: { label: "Re-audit", done: "queued for a fresh audit", description: "Each invoice is audited again against current contracts, shipments and BOLs. Invoices being audited right now are skipped." },
  },
  delete: {
    permission: "bills:delete",
    icon: <Trash2 className="h-3.5 w-3.5" />,
    spec: { label: "Delete", done: "deleted", danger: true, description: "The invoices and their audit history are removed. This cannot be undone." },
  },
};

/** Bulk bar for invoice tables; shows only the actions the signed-in role may take. */
export function BillBulkActions({ selected, onClear, onDone, actions }: {
  selected: ReadonlySet<string>;
  onClear: () => void;
  onDone: (result: BulkResult) => void;
  actions: BulkBillAction[];
}) {
  const { can } = useAuth();
  const bulk = useBulkAction((result) => {
    onClear();
    onDone(result);
  });
  const allowed = actions.filter((action) => can(BILL_ACTIONS[action].permission));
  return (
    <>
      <BulkBar count={selected.size} onClear={onClear}>
        {allowed.map((action) => {
          const { icon, spec } = BILL_ACTIONS[action];
          return (
            <Button
              key={action}
              size="sm"
              variant={spec.danger ? "danger" : action === "approve" ? "primary" : "secondary"}
              icon={icon}
              disabled={bulk.busy}
              onClick={() => bulk.request({ ...spec, run: (ids, notes) => api.bulkBills(ids, action, notes) }, [...selected])}
            >
              {spec.label}
            </Button>
          );
        })}
      </BulkBar>
      {bulk.dialog}
    </>
  );
}

export type StatusAction = { status: string; label: string; done: string };

/** Bulk bar for carriers, contracts and shipments: status changes and delete. */
export function RecordBulkActions({ kind, noun, selected, onClear, onDone, statuses, statusPermission = "records:write" }: {
  kind: "carriers" | "contracts" | "shipments";
  noun: string;
  selected: ReadonlySet<string>;
  onClear: () => void;
  onDone: (result: BulkResult) => void;
  statuses: StatusAction[];
  statusPermission?: Permission;
}) {
  const { can } = useAuth();
  const bulk = useBulkAction((result) => {
    onClear();
    onDone(result);
  });
  return (
    <>
      <BulkBar count={selected.size} onClear={onClear}>
        {can(statusPermission)
          ? statuses.map((item) => (
              <Button
                key={item.status}
                size="sm"
                variant="secondary"
                icon={item.status === "active" ? <Power className="h-3.5 w-3.5" /> : <Ban className="h-3.5 w-3.5" />}
                disabled={bulk.busy}
                onClick={() => bulk.request({
                  label: item.label,
                  done: item.done,
                  description: `Selected ${noun} are set to ${item.status.replace("_", " ")}.`,
                  run: (ids) => api.bulkRecords(kind, ids, "set_status", item.status),
                }, [...selected])}
              >
                {item.label}
              </Button>
            ))
          : null}
        {can("records:delete") ? (
          <Button
            size="sm"
            variant="danger"
            icon={<Trash2 className="h-3.5 w-3.5" />}
            disabled={bulk.busy}
            onClick={() => bulk.request({
              label: "Delete",
              done: "deleted",
              danger: true,
              description: `Selected ${noun} are removed. Any still used by other records are skipped with the reason.`,
              run: (ids) => api.bulkRecords(kind, ids, "delete"),
            }, [...selected])}
          >
            Delete
          </Button>
        ) : null}
      </BulkBar>
      {bulk.dialog}
    </>
  );
}
