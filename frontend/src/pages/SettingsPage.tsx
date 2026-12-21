import { Building2, Database, Handshake, KeyRound, Network, Pencil, Plus, ShieldCheck, Trash2, UserRound } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardBody, CardHeader } from "../components/ui/Card";
import { DescriptionList } from "../components/ui/DescriptionList";
import { Input, Select } from "../components/ui/Input";
import { ConfirmDialog, Modal } from "../components/ui/Overlay";
import { PageHeader } from "../components/ui/PageHeader";
import { ErrorState, LoadingBlock, Notice } from "../components/ui/States";
import { Tabs } from "../components/ui/Tabs";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { api } from "../lib/api";
import { DEMO_READ_ONLY_NOTE, roleLabels } from "../lib/permissions";
import { formatDateTime } from "../lib/format";
import { replaceParams } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { CompanyInput, PartnerFirm, PartnerInput } from "../types";

import { ScoringPolicyTab } from "../features/scoring/ScoringPolicyTab";

const GSTIN_PATTERN = /^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$/;

export function SettingsPage({ params }: { params?: URLSearchParams }) {
  const { can } = useAuth();
  const tabs = [
    { id: "scoring", label: "Scoring", icon: <ShieldCheck className="h-4 w-4" /> },
    { id: "profile", label: "My profile", icon: <UserRound className="h-4 w-4" /> },
    { id: "company", label: "Company", icon: <Building2 className="h-4 w-4" /> },
    { id: "partners", label: "CA partners", icon: <Handshake className="h-4 w-4" /> },
    ...(can("settings:manage") ? [{ id: "signin", label: "Sign-in", icon: <KeyRound className="h-4 w-4" /> }] : []),
    ...(can("workspace:admin") ? [{ id: "data", label: "Workspace data", icon: <Database className="h-4 w-4" /> }] : []),
  ];
  const initial = params?.get("tab");
  const [tab, setTab] = useState(tabs.some((item) => item.id === initial) ? initial! : "profile");
  useEffect(() => replaceParams({ tab: tab === "profile" ? undefined : tab }), [tab]);

  return (
    <>
      <PageHeader eyebrow="Admin" title="Settings" description="Your account, the company being audited, its chartered-accountant partner and workspace data." />
      <Tabs tabs={tabs} active={tab} onChange={setTab} />
      {tab === "scoring" ? <ScoringPolicyTab /> : null}
      {tab === "profile" ? <ProfileTab /> : null}
      {tab === "company" ? <CompanyTab /> : null}
      {tab === "partners" ? <PartnersTab /> : null}
      {tab === "signin" ? <SignInTab /> : null}
      {tab === "data" ? <DataTab /> : null}
    </>
  );
}

function ProfileTab() {
  const { session, signOut } = useAuth();
  const profile = useAsync(() => api.session(), []);
  const user = session?.user;
  if (!user) return null;
  return (
    <Card>
      <CardHeader title={user.display_name} description={user.email} actions={<Button variant="secondary" onClick={() => void signOut()}>Sign out</Button>} />
      <CardBody>
        <DescriptionList
          columns={3}
          items={[
            ["Email", user.email || user.username],
            ["Role", roleLabels[user.role] ?? user.role],
            ["Workspace", profile.data?.company_name ? `${profile.data.company_name} (${session.tenantId})` : session.tenantId],
            ["Session expires", formatDateTime(session.expiresAt)],
            ["Account type", profile.data?.is_demo ? "Demo workspace" : "Standard"],
          ]}
        />
        <p className="mt-5 text-xs text-slate-500 dark:text-zinc-400">To change your name, email or password, ask a workspace admin to update your account on the Team page.</p>
      </CardBody>
    </Card>
  );
}

function SignInTab() {
  const { canChange } = useAuth();
  const editable = canChange("settings:manage");
  const { showToast } = useToast();
  const state = useAsync(async () => ({ sso: await api.ssoConfig(), company: await api.company() }), []);
  const [busy, setBusy] = useState(false);

  async function setRequired(required: boolean) {
    const company = state.data?.company;
    if (!company) return;
    setBusy(true);
    try {
      await api.saveCompany({
        legal_name: company.legal_name, display_name: company.display_name, gstin: company.gstin,
        country: company.country, timezone: company.timezone, billing_email: company.billing_email,
        ca_partner_firm_id: company.ca_partner_firm?.id ?? null, sso_required: required,
      });
      showToast(required ? "Members now sign in with single sign-on." : "Password sign-in is allowed again.", "success");
      void state.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not update the sign-in policy.", "error");
    } finally {
      setBusy(false);
    }
  }

  if (state.loading && !state.data) return <Card><CardBody><LoadingBlock rows={3} /></CardBody></Card>;
  if (state.error) return <Card><ErrorState message={state.error} onRetry={state.reload} /></Card>;
  const sso = state.data?.sso;
  const company = state.data?.company;
  const required = Boolean(company?.sso_required);
  return (
    <Card>
      <CardHeader title="How members sign in" description="Everyone signs in with their work email. Single sign-on lets your identity provider (and its MFA policy) decide who gets in." />
      <CardBody className="grid gap-5">
        <DescriptionList
          columns={2}
          items={[
            ["Single sign-on", sso?.enabled ? <Badge tone="good">{sso.provider_name} connected</Badge> : <Badge tone="neutral">Not configured</Badge>],
            ["Password sign-in", required ? <Badge tone="neutral">Workspace admins only</Badge> : <Badge tone="good">Allowed</Badge>],
          ]}
        />
        {!sso?.enabled ? (
          <p className="rounded-xl bg-slate-50 p-4 text-sm text-slate-600 dark:bg-white/5 dark:text-zinc-300">
            Single sign-on is set up by whoever runs this deployment: an OpenID Connect app (Google Workspace, Microsoft Entra ID, Okta, Keycloak and others) configured with <code>OIDC_ISSUER</code>, <code>OIDC_CLIENT_ID</code> and <code>OIDC_REDIRECT_URI</code>.
          </p>
        ) : !company ? (
          <p className="text-sm text-slate-500">Save the company profile first.</p>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 p-4 dark:border-white/10">
            <div className="flex items-start gap-3">
              <ShieldCheck className="mt-0.5 h-5 w-5 text-emerald-700 dark:text-accent" />
              <div>
                <p className="font-semibold">Require single sign-on</p>
                <p className="mt-1 text-sm text-slate-500 dark:text-zinc-400">Members must use {sso.provider_name}; their passwords stop working. Workspace admins keep password sign-in as a fallback. Emails at the provider must match FreightFlow accounts.</p>
              </div>
            </div>
            {editable ? (
              <Button variant={required ? "secondary" : "primary"} loading={busy} onClick={() => void setRequired(!required)}>
                {required ? "Allow passwords again" : "Require SSO"}
              </Button>
            ) : <p className="text-xs text-slate-500">{DEMO_READ_ONLY_NOTE}</p>}
          </div>
        )}
      </CardBody>
    </Card>
  );
}

function CompanyTab() {
  const { canChange, isDemo } = useAuth();
  const { showToast } = useToast();
  const state = useAsync(async () => ({ company: await api.company(), partners: await api.partners() }), []);
  const [form, setForm] = useState<CompanyInput>({ legal_name: "", display_name: "", gstin: "", country: "IN", timezone: "Asia/Kolkata", billing_email: "", ca_partner_firm_id: null });
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const editable = canChange("settings:manage");

  useEffect(() => {
    const company = state.data?.company;
    if (company) {
      setForm({ legal_name: company.legal_name, display_name: company.display_name, gstin: company.gstin ?? "", country: company.country, timezone: company.timezone, billing_email: company.billing_email, ca_partner_firm_id: company.ca_partner_firm?.id ?? null });
    }
  }, [state.data]);

  if (state.error && !state.data) return <Card><ErrorState message={state.error} onRetry={state.reload} /></Card>;
  if (!state.data) return <Card><LoadingBlock rows={6} /></Card>;

  const errors = {
    legal_name: form.legal_name.trim().length < 2 ? "Required." : null,
    display_name: form.display_name.trim().length < 2 ? "Required." : null,
    gstin: form.gstin && !GSTIN_PATTERN.test(form.gstin.toUpperCase()) ? "15-character GSTIN." : null,
    billing_email: !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.billing_email) ? "Enter a valid email." : null,
  };

  async function save() {
    setTouched(true);
    if (Object.values(errors).some(Boolean)) return;
    setBusy(true);
    try {
      await api.saveCompany({ ...form, gstin: form.gstin?.toUpperCase() || null, ca_partner_firm_id: form.ca_partner_firm_id || null });
      showToast("Company profile saved.", "success");
      void state.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the company profile.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Company profile" description={state.data.company ? "The legal entity whose freight invoices are audited." : "Not set up yet. Fill this in to complete onboarding."} />
      <CardBody>
        <fieldset disabled={!editable} className="grid max-w-3xl gap-4 sm:grid-cols-2">
          <Input label="Legal name" required value={form.legal_name} onChange={(event) => setForm({ ...form, legal_name: event.target.value })} error={touched ? errors.legal_name : null} />
          <Input label="Display name" required value={form.display_name} onChange={(event) => setForm({ ...form, display_name: event.target.value })} error={touched ? errors.display_name : null} />
          <Input label="GSTIN" value={form.gstin ?? ""} onChange={(event) => setForm({ ...form, gstin: event.target.value.toUpperCase() })} error={touched ? errors.gstin : null} />
          <Input label="Billing email" type="email" required value={form.billing_email} onChange={(event) => setForm({ ...form, billing_email: event.target.value })} error={touched ? errors.billing_email : null} />
          <Select label="Country" value={form.country ?? "IN"} onChange={(event) => setForm({ ...form, country: event.target.value })}>
            <option value="IN">India</option>
          </Select>
          <Select label="Timezone" value={form.timezone ?? "Asia/Kolkata"} onChange={(event) => setForm({ ...form, timezone: event.target.value })}>
            <option value="Asia/Kolkata">Asia/Kolkata (IST)</option>
            <option value="UTC">UTC</option>
          </Select>
          <Select label="CA partner firm" value={form.ca_partner_firm_id ?? ""} onChange={(event) => setForm({ ...form, ca_partner_firm_id: event.target.value || null })} hint="The firm that reviews disputes and GST positions." wrapperClassName="sm:col-span-2">
            <option value="">None</option>
            {state.data.partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name}</option>)}
          </Select>
        </fieldset>
        {editable ? <div className="mt-6 flex justify-end"><Button onClick={save} loading={busy}>{state.data.company ? "Save changes" : "Create company profile"}</Button></div> : <p className="mt-4 text-xs text-slate-500">{isDemo ? DEMO_READ_ONLY_NOTE : "Only admins can change company settings."}</p>}
      </CardBody>
    </Card>
  );
}

const emptyPartner = (): PartnerInput => ({ name: "", registration_number: "", gstin: "", contact_name: "", contact_email: "", contact_phone: "" });

function PartnersTab() {
  const { canChange, isDemo } = useAuth();
  const { showToast } = useToast();
  const partners = useAsync(() => api.partners(), []);
  const [editing, setEditing] = useState<PartnerFirm | "new" | null>(null);
  const [deleting, setDeleting] = useState<PartnerFirm | null>(null);
  const [form, setForm] = useState<PartnerInput>(emptyPartner);
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const editable = canChange("settings:manage");

  useEffect(() => {
    setTouched(false);
    if (editing === "new") setForm(emptyPartner());
    else if (editing) setForm({ name: editing.name, registration_number: editing.registration_number ?? "", gstin: editing.gstin ?? "", contact_name: editing.contact_name, contact_email: editing.contact_email, contact_phone: editing.contact_phone ?? "" });
  }, [editing]);

  const errors = {
    name: form.name.trim().length < 2 ? "Required." : null,
    contact_name: form.contact_name.trim().length < 2 ? "Required." : null,
    contact_email: !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.contact_email) ? "Enter a valid email." : null,
    gstin: form.gstin && !GSTIN_PATTERN.test(form.gstin.toUpperCase()) ? "15-character GSTIN." : null,
  };

  async function save() {
    setTouched(true);
    if (Object.values(errors).some(Boolean) || !editing) return;
    setBusy(true);
    const payload: PartnerInput = { ...form, gstin: form.gstin?.toUpperCase() || null, registration_number: form.registration_number || null, contact_phone: form.contact_phone || null };
    try {
      if (editing === "new") await api.createPartner(payload);
      else await api.updatePartner(editing.id, payload);
      showToast(`${payload.name} saved.`, "success");
      setEditing(null);
      void partners.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the partner.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await api.deletePartner(deleting.id);
      showToast(`${deleting.name} deleted.`, "success");
      void partners.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not delete the partner.", "error");
    } finally {
      setBusy(false);
      setDeleting(null);
    }
  }

  return (
    <Card className="overflow-hidden">
      <CardHeader title="Chartered-accountant partners" description="Firms that advise on disputes and GST. Link one to your company profile." actions={editable ? <Button size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setEditing("new")}>Add partner</Button> : null} />
      {isDemo ? <CardBody className="pb-0"><Notice>{DEMO_READ_ONLY_NOTE}</Notice></CardBody> : null}
      {partners.loading && !partners.data ? <CardBody><LoadingBlock rows={3} /></CardBody> : null}
      {partners.error ? <ErrorState message={partners.error} onRetry={partners.reload} /> : null}
      {partners.data && !partners.data.length ? <CardBody><p className="text-sm text-slate-500">No partner firms yet.</p></CardBody> : null}
      <ul className="divide-y divide-slate-100 dark:divide-white/5">
        {(partners.data ?? []).map((partner) => (
          <li key={partner.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
            <div className="min-w-0">
              <p className="font-semibold">{partner.name} <Badge tone={partner.status === "active" ? "good" : "neutral"}>{partner.status}</Badge></p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-zinc-400">{partner.contact_name} · {partner.contact_email}{partner.contact_phone ? ` · ${partner.contact_phone}` : ""}</p>
              <p className="text-xs text-slate-400">{[partner.registration_number, partner.gstin].filter(Boolean).join(" · ")}</p>
            </div>
            {editable ? (
              <div className="flex gap-1">
                <Button size="icon" variant="ghost" aria-label={`Edit ${partner.name}`} onClick={() => setEditing(partner)}><Pencil className="h-4 w-4" /></Button>
                <Button size="icon" variant="ghost" aria-label={`Delete ${partner.name}`} onClick={() => setDeleting(partner)}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title={editing === "new" ? "Add CA partner" : "Edit CA partner"}
        footer={<><Button variant="secondary" onClick={() => setEditing(null)}>Cancel</Button><Button onClick={save} loading={busy}>Save</Button></>}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Firm name" required value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} error={touched ? errors.name : null} wrapperClassName="sm:col-span-2" />
          <Input label="ICAI registration" value={form.registration_number ?? ""} onChange={(event) => setForm({ ...form, registration_number: event.target.value })} />
          <Input label="GSTIN" value={form.gstin ?? ""} onChange={(event) => setForm({ ...form, gstin: event.target.value.toUpperCase() })} error={touched ? errors.gstin : null} />
          <Input label="Contact name" required value={form.contact_name} onChange={(event) => setForm({ ...form, contact_name: event.target.value })} error={touched ? errors.contact_name : null} />
          <Input label="Contact email" type="email" required value={form.contact_email} onChange={(event) => setForm({ ...form, contact_email: event.target.value })} error={touched ? errors.contact_email : null} />
          <Input label="Contact phone" value={form.contact_phone ?? ""} onChange={(event) => setForm({ ...form, contact_phone: event.target.value })} />
        </div>
      </Modal>
      <ConfirmDialog
        open={Boolean(deleting)}
        title="Delete this partner firm?"
        subject={deleting?.name ?? ""}
        description="A firm linked to the company profile cannot be deleted until it is unlinked."
        busy={busy}
        onConfirm={remove}
        onCancel={() => setDeleting(null)}
      />
    </Card>
  );
}

function DataTab() {
  const { isDemo } = useAuth();
  const { showToast } = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<"demo" | "all" | null>(null);

  async function run(key: string, action: () => Promise<{ message: string }>) {
    setBusy(key);
    try {
      const result = await action();
      showToast(result.message, "success");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "The action failed.", "error");
    } finally {
      setBusy(null);
      setConfirm(null);
    }
  }

  const actions = [
    { key: "load", title: "Load demo data", text: "Adds sample carriers, contracts, shipments and invoices tagged as demo data, so you can try the full workflow.", button: <Button variant="secondary" loading={busy === "load"} onClick={() => void run("load", api.loadDemo)}>Load demo data</Button>, icon: <Database className="h-4 w-4" /> },
    { key: "rebuild", title: "Rebuild evidence graph", text: "Re-syncs the relationship graph used for anomaly detection from the database. Safe to run any time.", button: <Button variant="secondary" loading={busy === "rebuild"} onClick={() => void run("rebuild", api.rebuildGraph)}>Rebuild graph</Button>, icon: <Network className="h-4 w-4" /> },
    { key: "demo", title: "Remove demo data", text: "Deletes only records created by “Load demo data”. Your own records are untouched.", button: <Button variant="secondary" onClick={() => setConfirm("demo")}>Remove demo data</Button>, icon: <Trash2 className="h-4 w-4" /> },
  ];

  return (
    <div className="grid gap-6">
      <Card>
        <CardHeader title="Workspace data" description="Admin-only tools. Every action is recorded." />
        <ul className="divide-y divide-slate-100 dark:divide-white/5">
          {actions.map((action) => (
            <li key={action.key} className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
              <div className="flex max-w-xl gap-3">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-slate-100 text-slate-600 dark:bg-white/10 dark:text-zinc-200">{action.icon}</span>
                <div><p className="text-sm font-semibold">{action.title}</p><p className="mt-0.5 text-xs leading-5 text-slate-500 dark:text-zinc-400">{action.text}</p></div>
              </div>
              {action.button}
            </li>
          ))}
        </ul>
      </Card>
      <Card className="border-rose-200 dark:border-rose-400/20">
        <CardHeader title="Danger zone" />
        <CardBody className="flex flex-wrap items-center justify-between gap-4">
          <div className="max-w-xl">
            <p className="text-sm font-semibold">Delete all workspace data</p>
            <p className="mt-0.5 text-xs leading-5 text-slate-500 dark:text-zinc-400">Permanently removes every invoice, shipment, BOL, contract, carrier and audit record in this workspace. Users and the company profile are kept.</p>
          </div>
          {isDemo ? <p className="text-xs text-slate-500">Not available in the shared demo workspace.</p> : <Button variant="danger" onClick={() => setConfirm("all")}>Delete all data</Button>}
        </CardBody>
      </Card>
      <ConfirmDialog
        open={confirm === "demo"}
        title="Remove demo data?"
        description="Demo carriers, contracts, shipments, BOLs and invoices are deleted."
        confirmLabel="Remove"
        busy={busy === "demo"}
        onConfirm={() => void run("demo", api.deleteDemo)}
        onCancel={() => setConfirm(null)}
      />
      <ConfirmDialog
        open={confirm === "all"}
        title="Delete all workspace data?"
        description="This cannot be undone. Type DELETE_ALL to confirm."
        requireText="DELETE_ALL"
        confirmLabel="Delete everything"
        busy={busy === "all"}
        onConfirm={() => void run("all", api.deleteAllData)}
        onCancel={() => setConfirm(null)}
      />
    </div>
  );
}
