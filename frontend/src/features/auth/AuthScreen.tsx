import { ArrowRight, BarChart3, Building2, Check, CheckCircle2, FileSearch, KeyRound, Play, ShieldCheck, Sparkles, Truck, UserPlus, Zap } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button, focusRing } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Drawer } from "../../components/ui/Overlay";
import { useAuth } from "../../context/AuthContext";
import { API_BASE, api } from "../../lib/api";
import type { SsoConfig } from "../../types";

type Mode = "signin" | "signup";

const proof = ["Contract-aware validation", "Human-in-the-loop controls", "Every decision traceable"];

/** The demo/demo login is advertised in Vite dev mode and in builds that opt in. */
const SHOW_DEMO_LOGIN = import.meta.env.DEV || import.meta.env.VITE_SHOW_DEV_ACCOUNTS === "true";

export function AuthScreen({
  initialMode = null,
  ssoTicket = null,
  ssoError = null,
}: {
  initialMode?: Mode | null;
  ssoTicket?: string | null;
  ssoError?: string | null;
}) {
  const { notice } = useAuth();
  const [mode, setMode] = useState<Mode | null>(initialMode ?? (notice ? "signin" : null));

  useEffect(() => {
    // Start waking a sleeping backend while the visitor reads the landing page.
    void api.wake();
  }, []);
  useEffect(() => {
    if (initialMode) setMode(initialMode);
  }, [initialMode]);
  useEffect(() => {
    if (notice) setMode("signin");
  }, [notice]);

  const openDemo = () => (window.location.hash = "demo");
  const close = () => {
    setMode(null);
    if (window.location.hash.startsWith("#/sign")) window.history.replaceState(null, "", window.location.pathname);
  };

  return (
    <div className="min-h-screen overflow-hidden bg-[#07110f] text-white">
      <nav className="relative z-20 mx-auto flex max-w-7xl items-center justify-between gap-3 px-5 py-5 lg:px-8">
        <a href="#top" className={`flex items-center gap-3 rounded-xl ${focusRing}`}>
          <span className="grid h-10 w-10 place-items-center rounded-xl bg-[#d8ff5f] text-[#07110f]"><Truck className="h-5 w-5" /></span>
          <span>
            <strong className="block leading-none">FreightFlow</strong>
            <small className="text-[10px] uppercase tracking-[0.2em] text-white/45">Freight audit control tower</small>
          </span>
        </a>
        <div className="hidden items-center gap-8 text-sm text-white/60 md:flex">
          <a href="#platform" className="hover:text-white">Platform</a>
          <a href="#workflow" className="hover:text-white">How it works</a>
          <a href="#controls" className="hover:text-white">Controls</a>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => setMode("signin")} className={`rounded-lg px-3 py-2 text-sm text-white/75 hover:text-white ${focusRing}`}>Sign in</button>
          <Button variant="accent" onClick={() => setMode("signup")} className="hidden sm:inline-flex">Create workspace</Button>
        </div>
      </nav>

      <section id="top" className="relative mx-auto grid max-w-7xl items-center gap-14 px-5 pb-20 pt-10 lg:grid-cols-[.95fr_1.05fr] lg:px-8 lg:pb-28 lg:pt-20">
        <div className="absolute -left-48 top-0 h-[500px] w-[500px] rounded-full bg-emerald-500/10 blur-[120px]" />
        <div className="relative z-10">
          <div className="inline-flex items-center gap-2 rounded-full border border-[#d8ff5f]/20 bg-[#d8ff5f]/10 px-3 py-1.5 text-xs font-semibold text-[#d8ff5f]">
            <Sparkles className="h-3.5 w-3.5" /> Freight audit for Indian shippers
          </div>
          <h1 className="mt-6 text-4xl font-semibold leading-[1.04] tracking-[-0.045em] sm:text-6xl lg:text-[68px]">
            Pay every carrier<br /><span className="text-[#d8ff5f]">exactly what you owe.</span>
          </h1>
          <p className="mt-6 max-w-xl text-lg leading-8 text-white/60">
            Audit carrier invoices against contracts, shipments and signed bills of lading. Clean bills clear on their own; your team handles only the exceptions and disputes.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Button variant="accent" size="lg" onClick={() => setMode("signup")} icon={<UserPlus className="h-4 w-4" />}>Create a workspace</Button>
            <button onClick={openDemo} className={`inline-flex h-12 items-center gap-2 rounded-xl border border-white/15 px-6 text-sm font-medium text-white/85 transition hover:bg-white/10 ${focusRing}`}>
              <Play className="h-4 w-4" /> Try the interactive demo
            </button>
          </div>
          <div className="mt-8 flex flex-wrap gap-x-6 gap-y-3">
            {proof.map((item) => <span key={item} className="flex items-center gap-2 text-xs text-white/50"><Check className="h-3.5 w-3.5 text-emerald-400" /> {item}</span>)}
          </div>
        </div>

        <ProductPreview />
      </section>

      <IntroVideo />

      <section id="platform" className="bg-[#f4f7f6] px-5 py-20 text-slate-950 lg:px-8">
        <div className="mx-auto max-w-7xl">
          <div className="max-w-2xl">
            <p className="text-xs font-bold uppercase tracking-[0.22em] text-emerald-700">One operating layer</p>
            <h2 className="mt-4 text-3xl font-semibold tracking-[-0.035em] md:text-5xl">From invoice intake to an accountable payment decision.</h2>
          </div>
          <div className="mt-12 grid gap-5 md:grid-cols-3">
            {[
              { icon: Zap, title: "Exact financial checks", text: "Rates, minimum charges, fuel surcharge revisions, GST slabs, totals, duplicates and weight against delivered BOLs." },
              { icon: FileSearch, title: "Evidence on every bill", text: "Each decision links the contract rate row, shipment, BOLs and earlier bills that justify it." },
              { icon: ShieldCheck, title: "Bounded AI", text: "AI only resolves carrier names and genuinely ambiguous contracts. Money checks stay deterministic and reproducible." },
            ].map(({ icon: Icon, title, text }, index) => (
              <article key={title} className={`rounded-3xl border p-7 ${index === 1 ? "border-[#173b33] bg-[#173b33] text-white" : "border-slate-200 bg-white"}`}>
                <span className={`grid h-11 w-11 place-items-center rounded-xl ${index === 1 ? "bg-[#d8ff5f] text-[#07110f]" : "bg-emerald-50 text-emerald-800"}`}><Icon className="h-5 w-5" /></span>
                <h3 className="mt-7 text-xl font-semibold">{title}</h3>
                <p className={`mt-3 text-sm leading-6 ${index === 1 ? "text-white/60" : "text-slate-500"}`}>{text}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section id="workflow" className="bg-white px-5 py-20 text-slate-950 lg:px-8">
        <div className="mx-auto grid max-w-7xl gap-12 lg:grid-cols-[.7fr_1.3fr]">
          <div>
            <p className="text-xs font-bold uppercase tracking-[0.22em] text-emerald-700">Workflow</p>
            <h2 className="mt-4 text-3xl font-semibold tracking-[-0.035em] md:text-4xl">A calm queue, even at month end.</h2>
            <p className="mt-4 leading-7 text-slate-500">Load your carriers, contracts and shipments once. Every invoice after that is audited in the background.</p>
          </div>
          <div className="grid gap-3">
            {[
              ["01", "Set up master data", "Carriers, contracts with rate cards, shipments and BOLs."],
              ["02", "Ingest invoices", "Enter one bill or import a CSV/JSON batch from your ERP."],
              ["03", "Audit automatically", "Clean bills are approved; exceptions pause for a reviewer."],
              ["04", "Resolve and pay", "Dispute overcharges, record credit notes and export approved bills."],
            ].map(([number, title, text]) => (
              <div key={number} className="grid grid-cols-[52px_1fr] gap-4 rounded-2xl border border-slate-200 p-5">
                <span className="grid h-10 w-10 place-items-center rounded-xl bg-slate-100 text-xs font-bold text-emerald-800">{number}</span>
                <div><h3 className="font-semibold">{title}</h3><p className="mt-1 text-sm text-slate-500">{text}</p></div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section id="controls" className="border-t border-white/10 px-5 py-16 lg:px-8">
        <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-8 md:flex-row md:items-center">
          <div>
            <p className="text-sm font-semibold text-[#d8ff5f]">See it before you sign up</p>
            <h2 className="mt-3 max-w-2xl text-2xl font-semibold tracking-tight md:text-3xl">Walk a batch of synthetic bills through validation, evidence and decision — entirely in your browser.</h2>
          </div>
          <Button size="lg" onClick={openDemo} className="bg-white text-[#07110f] hover:bg-white/90 dark:bg-white dark:text-[#07110f]" icon={<Play className="h-4 w-4" />}>Open interactive demo</Button>
        </div>
      </section>

      <footer className="border-t border-white/10 px-5 py-8 text-xs text-white/40 lg:px-8">
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-3 sm:flex-row"><span>© 2026 FreightFlow AI</span><span>Auditable automation for freight finance</span></div>
      </footer>

      <Drawer open={mode === "signin"} onClose={close} width="md" eyebrow="Welcome back" title="Sign in to FreightFlow" description="Use your work email. We open the workspace your account belongs to.">
        <SignInForm onSwitch={() => setMode("signup")} ssoTicket={ssoTicket} ssoError={ssoError} />
      </Drawer>
      <Drawer open={mode === "signup"} onClose={close} width="md" eyebrow="New workspace" title="Create your FreightFlow workspace" description="You become the workspace admin and can invite your team afterwards.">
        <SignUpForm onSwitch={() => setMode("signin")} />
      </Drawer>
    </div>
  );
}

/** The 20-second product intro. Autoplays muted only when the visitor allows motion. */
function IntroVideo() {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [reducedMotion, setReducedMotion] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => setReducedMotion(query.matches);
    query.addEventListener("change", sync);
    return () => query.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    if (reducedMotion) {
      video.pause();
    } else {
      video.muted = true;
      video.play().catch(() => undefined);
    }
  }, [reducedMotion]);

  const media = `${import.meta.env.BASE_URL}media`;
  return (
    <section id="intro" aria-labelledby="intro-title" className="relative px-5 pb-20 lg:px-8 lg:pb-28">
      <div className="mx-auto max-w-6xl">
        <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
          <div>
            <p className="text-sm font-semibold text-[#d8ff5f]">FreightFlow in 20 seconds</p>
            <h2 id="intro-title" className="mt-3 max-w-2xl text-2xl font-semibold tracking-tight md:text-3xl">Audited against the contract, held for review, disputed with the carrier.</h2>
          </div>
          <p id="intro-summary" className="max-w-sm text-sm leading-6 text-white/60">
            Sample invoices are checked against contract, shipment and BOL. Clean bills are approved; a GST overcharge is held and a reviewer disputes it.
          </p>
        </div>
        <div className="mt-8 overflow-hidden rounded-[28px] border border-white/10 bg-[#0d1b18] p-2 shadow-[0_40px_120px_rgba(0,0,0,.45)] sm:p-3">
          <video
            ref={videoRef}
            className={`block aspect-video w-full rounded-[20px] bg-[#07110f] ${focusRing}`}
            src={`${media}/intro.mp4`}
            poster={`${media}/intro.jpg`}
            preload="metadata"
            autoPlay={!reducedMotion}
            muted
            loop
            playsInline
            controls
            aria-label="FreightFlow product intro video"
            aria-describedby="intro-summary"
          />
        </div>
      </div>
    </section>
  );
}

/** True once `busy` has lasted `ms`: a sleeping free-plan backend needs about a minute to start. */
function useSlow(busy: boolean, ms = 5000): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!busy) {
      setSlow(false);
      return undefined;
    }
    const handle = window.setTimeout(() => setSlow(true), ms);
    return () => window.clearTimeout(handle);
  }, [busy, ms]);
  return slow;
}

function SlowServerNotice({ show }: { show: boolean }) {
  if (!show) return null;
  return (
    <p role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-400/20 dark:bg-amber-400/10 dark:text-amber-100">
      Starting the server. After a quiet period this can take up to a minute; please keep this page open.
    </p>
  );
}

function FormError({ message }: { message: string | null }) {
  if (!message) return null;
  return <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-700 dark:border-rose-400/20 dark:bg-rose-400/10 dark:text-rose-200">{message}</p>;
}

const SSO_ERRORS: Record<string, string> = {
  no_account: "No active FreightFlow account uses that email. Ask your workspace admin to invite you.",
  email_not_verified: "Your identity provider did not confirm your email address.",
  cancelled: "Single sign-on was cancelled.",
  expired: "That sign-in attempt expired. Please try again.",
  provider_unavailable: "Your identity provider could not be reached. Please try again.",
};

function SignInForm({ onSwitch, ssoTicket, ssoError }: { onSwitch: () => void; ssoTicket: string | null; ssoError: string | null }) {
  const { signIn, completeSso, notice, clearNotice } = useAuth();
  const [email, setEmail] = useState(() => localStorage.getItem("freightflow-last-email") ?? "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(ssoError ? SSO_ERRORS[ssoError] ?? "Single sign-on failed. Please try again." : null);
  const [busy, setBusy] = useState(false);
  const slow = useSlow(busy);
  const [sso, setSso] = useState<SsoConfig | null>(null);
  const exchanging = useRef(false);

  useEffect(() => {
    api.ssoConfig().then(setSso).catch(() => setSso(null));
  }, []);

  useEffect(() => {
    if (!ssoTicket || exchanging.current) return;
    exchanging.current = true;
    setBusy(true);
    completeSso(ssoTicket).catch((err) => {
      setError(err instanceof Error ? err.message : "Single sign-on failed.");
      window.history.replaceState(null, "", `${window.location.pathname}#/signin`);
      setBusy(false);
    });
  }, [ssoTicket, completeSso]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(email, password);
      if (email.includes("@")) localStorage.setItem("freightflow-last-email", email.trim());
      window.location.hash = "#/overview";
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  if (ssoTicket && busy) {
    return <p className="text-sm text-slate-500 dark:text-zinc-400" role="status">Signing you in…</p>;
  }

  return (
    <div className="grid gap-6">
      {notice ? (
        <p className="flex items-start justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-400/20 dark:bg-amber-400/10 dark:text-amber-100">
          {notice}
          <button onClick={clearNotice} className="text-xs underline">Dismiss</button>
        </p>
      ) : null}
      {sso?.enabled ? (
        <div className="grid gap-4">
          <a href={`${API_BASE}/auth/oidc/start`} className={`inline-flex h-12 items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-6 text-sm font-semibold text-slate-900 transition hover:bg-slate-50 dark:border-white/15 dark:bg-white/[0.06] dark:text-white dark:hover:bg-white/10 ${focusRing}`}>
            <ShieldCheck className="h-4 w-4" /> Continue with {sso.provider_name}
          </a>
          <div className="flex items-center gap-3 text-xs text-slate-400"><span className="h-px flex-1 bg-slate-200 dark:bg-white/10" />or use your password<span className="h-px flex-1 bg-slate-200 dark:bg-white/10" /></div>
        </div>
      ) : null}
      <form className="grid gap-4" onSubmit={submit}>
        <Input label="Email" required autoComplete="username" inputMode="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@company.com" />
        <Input label="Password" required type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} />
        <FormError message={error} />
        <SlowServerNotice show={slow} />
        <Button type="submit" size="lg" loading={busy} icon={<KeyRound className="h-4 w-4" />}>Sign in</Button>
      </form>
      <p className="text-sm text-slate-500 dark:text-zinc-400">
        New to FreightFlow? <button onClick={onSwitch} className="font-semibold text-emerald-700 hover:underline dark:text-[#d8ff5f]">Create a workspace</button>
      </p>
      {SHOW_DEMO_LOGIN ? (
        <button
          type="button"
          onClick={() => {
            setEmail("demo");
            setPassword("demo");
          }}
          className="flex items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left text-xs text-slate-600 hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:border-white/10 dark:bg-white/[0.04] dark:text-zinc-300 dark:hover:bg-white/10"
        >
          <span>
            <span className="block font-semibold text-slate-800 dark:text-white">Demo login</span>
            Email <code>demo</code> · password <code>demo</code> opens the demo workspace with sample data as workspace admin.
          </span>
          <span className="shrink-0 font-semibold text-emerald-700 dark:text-[#d8ff5f]">Fill in</span>
        </button>
      ) : null}
    </div>
  );
}

function SignUpForm({ onSwitch }: { onSwitch: () => void }) {
  const { signUp } = useAuth();
  const [form, setForm] = useState({ company_name: "", display_name: "", email: "", password: "", confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const slow = useSlow(busy);
  const update = (key: keyof typeof form, value: string) => setForm((current) => ({ ...current, [key]: value }));

  const passwordError = form.password && form.password.length < 8 ? "Use at least 8 characters." : null;
  const confirmError = form.confirm && form.confirm !== form.password ? "Passwords do not match." : null;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (passwordError || confirmError) return;
    setBusy(true);
    setError(null);
    try {
      const { confirm: _confirm, ...payload } = form;
      await signUp(payload);
      localStorage.setItem("freightflow-last-email", payload.email.trim());
      window.location.hash = "#/overview";
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the workspace.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="grid gap-4" onSubmit={submit}>
      <div className="flex items-center gap-3 rounded-2xl bg-emerald-50 p-4 text-sm text-emerald-900 dark:bg-emerald-400/10 dark:text-emerald-100">
        <Building2 className="h-5 w-5 shrink-0" /> Your company workspace and admin account are created together. You sign in with your email from then on.
      </div>
      <Input label="Company name" required value={form.company_name} onChange={(event) => update("company_name", event.target.value)} placeholder="Acme Industries Pvt Ltd" />
      <div className="grid gap-4 sm:grid-cols-2">
        <Input label="Your name" required autoComplete="name" value={form.display_name} onChange={(event) => update("display_name", event.target.value)} />
        <Input label="Work email" required type="email" autoComplete="email" value={form.email} onChange={(event) => update("email", event.target.value)} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Input label="Password" required type="password" autoComplete="new-password" value={form.password} onChange={(event) => update("password", event.target.value)} error={passwordError} />
        <Input label="Confirm password" required type="password" autoComplete="new-password" value={form.confirm} onChange={(event) => update("confirm", event.target.value)} error={confirmError} />
      </div>
      <FormError message={error} />
      <SlowServerNotice show={slow} />
      <Button type="submit" size="lg" loading={busy} icon={<ArrowRight className="h-4 w-4" />}>Create workspace</Button>
      <p className="text-sm text-slate-500 dark:text-zinc-400">
        Already have an account? <button type="button" onClick={onSwitch} className="font-semibold text-emerald-700 hover:underline dark:text-[#d8ff5f]">Sign in</button>
      </p>
    </form>
  );
}

function ProductPreview() {
  return (
    <div className="relative" aria-hidden>
      <div className="absolute -inset-16 rounded-full bg-[#d8ff5f]/[0.05] blur-3xl" />
      <div className="relative overflow-hidden rounded-[28px] border border-white/10 bg-[#0d1b18] p-3 shadow-[0_40px_120px_rgba(0,0,0,.45)]">
        <div className="rounded-[22px] bg-[#f7f9f8] p-5 text-slate-900">
          <div className="flex items-center justify-between border-b border-slate-200 pb-4">
            <div><p className="text-[10px] font-bold uppercase tracking-[0.18em] text-emerald-700">Overview</p><h2 className="mt-1 text-lg font-semibold">This month</h2></div>
            <div className="flex items-center gap-2 rounded-full bg-emerald-50 px-3 py-1 text-[10px] font-semibold text-emerald-700"><span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Auditing</div>
          </div>
          <div className="mt-4 grid grid-cols-3 gap-3">
            {[["Billed", "₹76.3L", "370 invoices"], ["Held for review", "₹4.1L", "38 exceptions"], ["Recovered", "₹1.9L", "credit notes"]].map(([label, value, note]) => (
              <div key={label} className="rounded-xl border border-slate-200 bg-white p-3"><p className="text-[9px] uppercase tracking-wide text-slate-400">{label}</p><p className="mt-2 text-lg font-semibold sm:text-xl">{value}</p><p className="mt-1 text-[9px] text-emerald-600">{note}</p></div>
            ))}
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-[1.35fr_.65fr]">
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between"><p className="text-xs font-semibold">Daily intake</p><BarChart3 className="h-4 w-4 text-emerald-700" /></div>
              <div className="mt-5 flex h-24 items-end gap-1.5">{[42, 68, 54, 80, 64, 91, 76, 96, 82, 100, 70, 88].map((height, index) => <div key={index} className={`flex-1 rounded-t ${index === 11 ? "bg-[#173b33]" : "bg-emerald-100"}`} style={{ height: `${height}%` }} />)}</div>
            </div>
            <div className="rounded-xl bg-[#102e27] p-4 text-white"><p className="text-[9px] uppercase tracking-wide text-white/45">Auto-approved</p><p className="mt-3 text-3xl font-semibold text-[#d8ff5f]">91%</p><p className="text-[10px] text-white/50">of clean invoices</p></div>
          </div>
          <div className="mt-3 flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50 p-3">
            <div className="flex items-center gap-3"><span className="grid h-8 w-8 place-items-center rounded-lg bg-amber-100 text-amber-700"><FileSearch className="h-4 w-4" /></span><div><p className="text-xs font-semibold">GST charged at 18% on a 12% contract</p><p className="text-[9px] text-slate-500">KRW/25-26/00412 · ₹2,184 over</p></div></div>
            <span className="rounded-lg bg-white px-3 py-1.5 text-[9px] font-semibold shadow-sm">Review</span>
          </div>
        </div>
      </div>
      <div className="absolute -bottom-5 -left-6 hidden items-center gap-3 rounded-2xl border border-white/10 bg-[#12221e] p-3 shadow-2xl sm:flex">
        <span className="grid h-9 w-9 place-items-center rounded-xl bg-emerald-400/15 text-emerald-300"><CheckCircle2 className="h-5 w-5" /></span>
        <div><p className="text-xs font-semibold">Invoice approved</p><p className="text-[10px] text-white/40">Matched contract and BOL</p></div>
      </div>
    </div>
  );
}
