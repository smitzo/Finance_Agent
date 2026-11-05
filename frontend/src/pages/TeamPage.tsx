import { KeyRound, Pencil, Plus, Trash2, UserX, Users } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { Input, Select } from "../components/ui/Input";
import { ConfirmDialog, Drawer } from "../components/ui/Overlay";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState } from "../components/ui/States";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { api } from "../lib/api";
import { roleLabels } from "../lib/permissions";
import { useAsync } from "../lib/useAsync";
import type { Role, User } from "../types";

type EditableRole = Exclude<Role, "demo_admin">;

const roleHelp: Record<EditableRole, string> = {
  viewer: "Read-only access to invoices, master data and analytics.",
  reviewer: "Adds invoices, decides exceptions, resolves disputes and maintains carriers, contracts and shipments.",
  admin: "Everything, plus deletes, team management, company settings and workspace data tools.",
};

export function TeamPage() {
  const { session } = useAuth();
  const { showToast } = useToast();
  const users = useAsync(() => api.users(), []);
  const [editing, setEditing] = useState<User | "new" | null>(null);
  const [deleting, setDeleting] = useState<User | null>(null);
  const [busy, setBusy] = useState(false);
  const me = session?.user.id;

  async function toggleActive(user: User) {
    try {
      await api.updateUser(user.id, { status: user.status === "active" ? "inactive" : "active" });
      showToast(user.status === "active" ? `${user.display_name} deactivated and signed out.` : `${user.display_name} reactivated.`, "success");
      void users.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not update the user.", "error");
    }
  }

  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await api.deleteUser(deleting.id);
      showToast(`${deleting.display_name} removed.`, "success");
      void users.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not remove the user.", "error");
    } finally {
      setBusy(false);
      setDeleting(null);
    }
  }

  const columns: Column<User>[] = [
    {
      key: "name",
      header: "Member",
      render: (row) => (
        <div className="flex items-center gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[#173b33] text-xs font-bold text-[#d8ff5f]">{(row.display_name || row.username).slice(0, 2).toUpperCase()}</span>
          <div className="min-w-0">
            <p className="truncate font-semibold">{row.display_name}{row.id === me ? <span className="ml-2 text-xs font-normal text-slate-500">(you)</span> : null}</p>
            <p className="truncate text-xs text-slate-500 dark:text-zinc-400">{row.email}</p>
          </div>
        </div>
      ),
    },
    { key: "username", header: "Username", hideOnMobile: true, render: (row) => <span className="font-mono text-xs">{row.username}</span> },
    { key: "role", header: "Role", render: (row) => <Badge tone={row.role === "admin" || row.role === "demo_admin" ? "accent" : row.role === "reviewer" ? "info" : "neutral"}>{roleLabels[row.role] ?? row.role}</Badge> },
    { key: "status", header: "Status", render: (row) => <Badge tone={row.status === "active" ? "good" : "neutral"}>{row.status}</Badge> },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) =>
        row.id === me || row.role === "demo_admin" ? null : (
          <div className="flex justify-end gap-1">
            <Button size="icon" variant="ghost" aria-label={`Edit ${row.display_name}`} onClick={() => setEditing(row)}><Pencil className="h-4 w-4" /></Button>
            <Button size="icon" variant="ghost" aria-label={row.status === "active" ? `Deactivate ${row.display_name}` : `Reactivate ${row.display_name}`} title={row.status === "active" ? "Deactivate" : "Reactivate"} onClick={() => void toggleActive(row)}><UserX className="h-4 w-4" /></Button>
            <Button size="icon" variant="ghost" aria-label={`Remove ${row.display_name}`} onClick={() => setDeleting(row)}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
          </div>
        ),
    },
  ];

  return (
    <>
      <PageHeader
        eyebrow="Admin"
        title="Team"
        description="People with access to this workspace and what they can do. Deactivating someone signs them out immediately."
        actions={<Button icon={<Plus className="h-4 w-4" />} onClick={() => setEditing("new")}>Invite member</Button>}
      />
      <section className="grid gap-4 md:grid-cols-3">
        {(Object.keys(roleHelp) as EditableRole[]).map((role) => (
          <div key={role} className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-[#0a1513]">
            <p className="text-sm font-semibold">{roleLabels[role]}</p>
            <p className="mt-1 text-xs leading-5 text-slate-500 dark:text-zinc-400">{roleHelp[role]}</p>
          </div>
        ))}
      </section>
      <Card className="overflow-hidden">
        <DataTable
          rows={users.data ?? []}
          columns={columns}
          loading={users.loading}
          error={users.error}
          onRetry={users.reload}
          getRowId={(row) => row.id}
          empty={<EmptyState icon={<Users className="h-5 w-5" />} title="Only you so far" description="Invite reviewers to share the exception queue." />}
        />
      </Card>
      <UserDrawer user={editing} onClose={() => setEditing(null)} onSaved={() => void users.reload()} />
      <ConfirmDialog
        open={Boolean(deleting)}
        title="Remove this member?"
        subject={deleting ? `${deleting.display_name} (${deleting.username})` : ""}
        description="They lose access immediately. Their past decisions stay in the audit trail under their name."
        confirmLabel="Remove"
        busy={busy}
        onConfirm={remove}
        onCancel={() => setDeleting(null)}
      />
    </>
  );
}

function UserDrawer({ user, onClose, onSaved }: { user: User | "new" | null; onClose: () => void; onSaved: () => void }) {
  const { showToast } = useToast();
  const isNew = user === "new";
  const [form, setForm] = useState({ username: "", display_name: "", email: "", role: "reviewer" as EditableRole, password: "" });
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setTouched(false);
    if (user === "new") setForm({ username: "", display_name: "", email: "", role: "reviewer", password: "" });
    else if (user) setForm({ username: user.username, display_name: user.display_name, email: user.email, role: user.role === "demo_admin" ? "admin" : user.role, password: "" });
  }, [user]);

  const errors = {
    username: isNew && !/^[a-z0-9._-]{3,40}$/.test(form.username) ? "3–40 lowercase letters, digits, dot, dash or underscore." : null,
    display_name: form.display_name.trim().length < 2 ? "Required." : null,
    email: !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email) ? "Enter a valid email." : null,
    password: isNew ? (form.password.length < 8 ? "At least 8 characters." : null) : form.password && form.password.length < 8 ? "At least 8 characters." : null,
  };
  const invalid = Object.values(errors).some(Boolean);

  async function save() {
    setTouched(true);
    if (invalid || !user) return;
    setBusy(true);
    try {
      if (user === "new") {
        await api.createUser({ ...form, display_name: form.display_name.trim(), email: form.email.trim() });
        showToast(`${form.display_name} added. Share the workspace ID, username and password with them.`, "success");
      } else {
        await api.updateUser(user.id, { display_name: form.display_name.trim(), email: form.email.trim(), role: form.role, ...(form.password ? { password: form.password } : {}) });
        showToast(`${form.display_name} updated.`, "success");
      }
      onSaved();
      onClose();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the member.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      open={Boolean(user)}
      onClose={onClose}
      width="md"
      eyebrow="Team"
      title={isNew ? "Invite member" : `Edit ${typeof user === "object" && user ? user.display_name : ""}`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy}>{isNew ? "Add member" : "Save changes"}</Button></>}
    >
      <form className="grid gap-4" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <Input label="Full name" required value={form.display_name} onChange={(event) => setForm({ ...form, display_name: event.target.value })} error={touched ? errors.display_name : null} />
        <Input label="Email" type="email" required value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} error={touched ? errors.email : null} />
        <Input label="Username" required value={form.username} disabled={!isNew} autoComplete="off" onChange={(event) => setForm({ ...form, username: event.target.value.toLowerCase() })} error={touched ? errors.username : null} hint={isNew ? "Used to sign in." : "Usernames cannot be changed."} />
        <Select label="Role" value={form.role} onChange={(event) => setForm({ ...form, role: event.target.value as EditableRole })} hint={roleHelp[form.role]}>
          <option value="viewer">{roleLabels.viewer}</option>
          <option value="reviewer">{roleLabels.reviewer}</option>
          <option value="admin">{roleLabels.admin}</option>
        </Select>
        <Input
          label={isNew ? "Temporary password" : "Reset password"}
          type="password"
          autoComplete="new-password"
          required={isNew}
          value={form.password}
          onChange={(event) => setForm({ ...form, password: event.target.value })}
          error={touched ? errors.password : null}
          hint={isNew ? "At least 8 characters." : "Leave blank to keep the current password. Resetting signs them out."}
        />
        <p className="flex items-start gap-2 rounded-xl bg-slate-50 p-3 text-xs text-slate-500 dark:bg-white/5 dark:text-zinc-400"><KeyRound className="mt-0.5 h-3.5 w-3.5 shrink-0" />Passwords are stored hashed and never shown again.</p>
        <button type="submit" className="hidden" />
      </form>
    </Drawer>
  );
}
