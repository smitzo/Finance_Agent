import { ArrowRight, BarChart3, Building2, Check, CheckCircle2, ClipboardCheck, FileSearch, FileSpreadsheet, Gauge, Github, Gavel, History, KeyRound, ListChecks, Mail, Play, Plus, ShieldCheck, Sparkles, Truck, Users, Zap } from "lucide-react";
import { Suspense, lazy, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Button, focusRing } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Drawer } from "../../components/ui/Overlay";
import { FeedbackForm } from "../landing/FeedbackForm";
import { IntroVideo } from "../landing/IntroVideo";
import { useAuth } from "../../context/AuthContext";
import { API_BASE, api } from "../../lib/api";
import type { SsoConfig } from "../../types";

type Mode = "signin" | "signup";

// The demo and its sample data load after the hero, keeping the first paint small.
const WorkflowDemo = lazy(() => import("../landing/WorkflowDemo").then((m) => ({ default: m.WorkflowDemo })));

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
  useEffect(() => {
    // Old links to the standalone demo (#demo) land on How it works.
    const redirect = () => {
      if (window.location.hash !== "#demo" && window.location.hash !== "#/demo") return;
      window.history.replaceState(null, "", `${window.location.pathname}#how-it-works`);
      document.getElementById("how-it-works")?.scrollIntoView();
    };
    redirect();
    window.addEventListener("hashchange", redirect);
    return () => window.removeEventListener("hashchange", redirect);
  }, []);

  const close = () => {
    setMode(null);
    if (window.location.hash.startsWith("#/sign")) window.history.replaceState(null, "", window.location.pathname);
  };

  return (
    <div className="min-h-screen bg-forest-950 text-white">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-white focus:px-3 focus:py-2 focus:text-forest-950">Skip to content</a>
      <header className="sticky top-0 z-30 border-b border-white/[0.06] bg-forest-950/95 backdrop-blur-xl">
        <nav className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-5 py-3.5 lg:px-8" aria-label="Site">
          <a href="#top" className={`flex items-center gap-3 rounded-xl ${focusRing}`}>
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-accent text-accent-ink"><Truck className="h-[18px] w-[18px]" /></span>
            <strong className="text-[17px] font-semibold tracking-tight">FreightFlow</strong>
          </a>
          <div className="hidden items-center gap-8 text-sm text-white/65 md:flex">
            {navLinks.map(([target, label]) => <a key={target} href={`#${target}`} className={`rounded hover:text-white ${focusRing}`}>{label}</a>)}
          </div>
          <div className="flex items-center gap-2">
            <button onClick={() => setMode("signin")} className={`rounded-lg px-3 py-2 text-sm font-medium text-white/80 hover:text-white ${focusRing}`}>Sign in</button>
            <Button variant="accent" onClick={() => setMode("signup")} className="hidden sm:inline-flex">Create workspace</Button>
          </div>
        </nav>
      </header>

      <main id="main">
        <section id="top" className="relative overflow-hidden">
          <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(60%_50%_at_15%_0%,rgba(52,211,153,0.16),transparent_70%),radial-gradient(40%_40%_at_90%_30%,rgba(16,185,129,0.10),transparent_70%)]" />
          <div aria-hidden className="pointer-events-none absolute inset-0 bg-[linear-gradient(rgba(255,255,255,0.03)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,0.03)_1px,transparent_1px)] bg-[size:56px_56px] [mask-image:radial-gradient(70%_60%_at_50%_30%,black,transparent)]" />
          <div className="relative mx-auto grid max-w-7xl items-center gap-14 px-5 pb-20 pt-14 lg:grid-cols-[1fr_1.05fr] lg:px-8 lg:pb-28 lg:pt-20">
            <div>
              <a href={GITHUB_URL} target="_blank" rel="noreferrer" className={`group inline-flex max-w-full items-center gap-2.5 rounded-full border border-accent/25 bg-accent/10 px-3.5 py-1.5 text-xs transition hover:border-accent/50 hover:bg-accent/15 ${focusRing}`}>
                <span className="inline-flex shrink-0 items-center gap-1.5 font-semibold text-accent"><Github className="h-3.5 w-3.5" /> Open source</span>
                <span aria-hidden className="h-3.5 w-px shrink-0 bg-accent/30" />
                <span className="font-medium text-white/75 group-hover:text-white">Freight invoice audit<span className="hidden sm:inline"> for Indian shippers</span></span>
                <span className="sr-only"> (code on GitHub, opens in a new tab)</span>
              </a>
              <h1 className="mt-6 text-[42px] font-semibold leading-[1.03] tracking-[-0.045em] sm:text-6xl lg:text-[66px]">
                Pay every carrier <span className="bg-gradient-to-r from-emerald-300 to-accent bg-clip-text text-transparent">exactly what you owe.</span>
              </h1>
              <p className="mt-6 max-w-xl text-lg leading-8 text-white/65">
                FreightFlow checks every carrier invoice against your contracts, shipments and proof of delivery. Clean invoices are approved on their own; overcharges are held with the evidence your team needs to dispute them.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <Button variant="accent" size="lg" onClick={() => setMode("signup")} icon={<ArrowRight className="h-4 w-4" />}>Create your workspace</Button>
                <a href="#tour" className={`inline-flex h-12 items-center gap-2 rounded-xl border border-white/15 px-6 text-sm font-semibold text-white/90 transition hover:bg-white/[0.07] ${focusRing}`}>
                  <Play className="h-4 w-4" /> See it work
                </a>
              </div>
              <ul className="mt-8 flex flex-wrap gap-x-6 gap-y-3 text-sm text-white/55">
                {heroPoints.map((item) => <li key={item} className="flex items-center gap-2"><Check className="h-4 w-4 text-accent" /> {item}</li>)}
              </ul>
            </div>
            <ProductPreview />
          </div>
        </section>

        <section aria-label="What every invoice gets" className="border-y border-white/[0.06]">
          <dl className="mx-auto grid max-w-6xl divide-white/[0.06] px-5 sm:grid-cols-3 sm:divide-x lg:px-8">
            {facts.map(([value, label]) => (
              <div key={label} className="px-2 py-5 sm:px-8 sm:py-8 sm:first:pl-0">
                <dt className="sr-only">{label}</dt>
                <dd className="text-2xl font-semibold tracking-tight text-white sm:text-3xl">{value}</dd>
                <dd className="mt-1 text-sm text-white/55">{label}</dd>
              </div>
            ))}
          </dl>
        </section>

        <Band id="tour">
          <SectionIntro eyebrow="Product tour" title="See it catch an overcharge." text="A carrier invoice comes in, the audit finds the problem, and the evidence lands in front of the right reviewer." />
          <div className="mx-auto mt-14 max-w-5xl rounded-[22px] border border-white/10 bg-forest-900 p-2 shadow-[0_40px_120px_rgba(0,0,0,.45)] sm:p-3">
            <IntroVideo />
          </div>
        </Band>

        <Band id="product" tone="raised">
          <SectionIntro eyebrow="Product" title="Everything between a carrier invoice and a payment you can defend." text="One workspace for finance, logistics and your auditors: the checks, the queue, the disputes and the numbers." />
          <div className="mx-auto mt-14 grid max-w-6xl gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {features.map(({ icon: Icon, title, text }) => (
              <article key={title} className="rounded-2xl border border-white/[0.08] bg-white/[0.03] p-7 transition hover:border-white/[0.14]">
                <span className="grid h-10 w-10 place-items-center rounded-xl bg-accent/10 text-accent"><Icon className="h-5 w-5" /></span>
                <h3 className="mt-5 text-base font-semibold tracking-tight">{title}</h3>
                <p className="mt-2 text-sm leading-6 text-white/60">{text}</p>
              </article>
            ))}
          </div>
          <p className="mx-auto mt-12 flex max-w-2xl items-start justify-center gap-3 text-center text-base leading-7 text-white/75">
            <Sparkles className="mt-1 h-4 w-4 shrink-0 text-accent" aria-hidden />
            <span><strong className="font-semibold text-white">AI where it helps, never on the money.</strong> It only matches messy carrier names and picks between overlapping contracts. Every amount is checked by rules.</span>
          </p>
        </Band>

        <Band id="how-it-works">
          <SectionIntro eyebrow="How it works" title="Set up once. Every invoice after that is audited for you." />
          <ol className="mx-auto mt-14 grid max-w-6xl gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {steps.map(([number, title, text]) => (
              <li key={number} className="rounded-2xl border border-white/[0.08] bg-white/[0.03] p-6">
                <span className="text-xs font-bold tabular-nums text-accent">{number}</span>
                <h3 className="mt-3 text-base font-semibold">{title}</h3>
                <p className="mt-1.5 text-sm leading-6 text-white/60">{text}</p>
              </li>
            ))}
          </ol>
          <div className="mx-auto mt-16 max-w-6xl overflow-hidden rounded-[22px] border border-white/10 bg-forest-900 shadow-[0_40px_120px_rgba(0,0,0,.45)]">
            <div className="flex items-center gap-2 border-b border-white/[0.08] px-4 py-3" aria-hidden>
              <span className="h-2.5 w-2.5 rounded-full bg-white/15" /><span className="h-2.5 w-2.5 rounded-full bg-white/15" /><span className="h-2.5 w-2.5 rounded-full bg-white/15" />
              <span className="flex-1 text-center text-[11px] font-medium uppercase tracking-[0.16em] text-white/40">Sample audit · runs in your browser</span>
              <span className="w-12" />
            </div>
            <div className="bg-[#f4f7f6] p-2 text-slate-950 sm:p-3">
              <Suspense fallback={<div className="h-[640px] animate-pulse rounded-[20px] bg-white motion-reduce:animate-none" aria-busy="true" />}>
                <WorkflowDemo />
              </Suspense>
            </div>
          </div>
        </Band>

        <Band id="security" tone="raised">
          <SectionIntro eyebrow="Security and control" title="Built for the people who sign off on payments." text="Every workspace is isolated, every action is permissioned, and every decision can be traced back to its evidence." />
          <div className="mx-auto mt-14 grid max-w-6xl gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {controls.map(({ icon: Icon, title, text }) => (
              <article key={title} className="rounded-2xl border border-white/[0.08] bg-white/[0.03] p-7">
                <Icon className="h-5 w-5 text-accent" />
                <h3 className="mt-4 font-semibold">{title}</h3>
                <p className="mt-2 text-sm leading-6 text-white/60">{text}</p>
              </article>
            ))}
          </div>
        </Band>

        <Band id="faq">
          <SectionIntro eyebrow="Questions" title="What teams ask before they start." text="The short answers. For anything else, write to us below." />
          <div className="mx-auto mt-14 grid max-w-6xl items-start gap-4 md:grid-cols-2">
            {faqs.map(([question, answer]) => (
              <details key={question} className="group rounded-2xl border border-white/[0.08] bg-white/[0.03] transition open:border-white/[0.14]">
                <summary className={`flex cursor-pointer list-none items-center justify-between gap-4 rounded-2xl p-6 font-medium text-white/90 hover:text-white ${focusRing}`}>
                  {question}
                  <Plus className="h-4 w-4 shrink-0 text-white/45 transition group-open:rotate-45 motion-reduce:transition-none" />
                </summary>
                <p className="-mt-2 px-6 pb-6 text-sm leading-6 text-white/60">{answer}</p>
              </details>
            ))}
          </div>
        </Band>

        <Band id="contact" tone="raised">
          <SectionIntro eyebrow="Contact" title="Questions, ideas or a bug? Tell us." text="Email us directly, or draft a note here and send it from your email app." />
          <div className="mx-auto mt-14 grid max-w-6xl gap-4 lg:grid-cols-[1fr_1.6fr]">
            <div className="flex flex-col justify-between gap-8 rounded-2xl border border-white/[0.08] bg-white/[0.03] p-6 sm:p-7">
              <div>
                <span className="grid h-10 w-10 place-items-center rounded-xl bg-accent/10 text-accent"><Mail className="h-5 w-5" /></span>
                <h3 className="mt-5 text-base font-semibold">Contact us</h3>
                <p className="mt-2 text-sm leading-6 text-white/60">For a walkthrough, a pilot with your own carriers, or anything the FAQ does not answer.</p>
              </div>
              <a href={`mailto:${CONTACT_EMAIL}`} className={`inline-flex items-center gap-2 break-all rounded text-base font-semibold text-accent hover:underline ${focusRing}`}>
                {CONTACT_EMAIL} <ArrowRight className="h-4 w-4 shrink-0" />
              </a>
            </div>
            <FeedbackForm to={CONTACT_EMAIL} />
          </div>
        </Band>

        <section className="relative overflow-hidden border-t border-white/[0.06] px-5 py-24 text-center lg:px-8 lg:py-32">
          <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(45%_70%_at_50%_100%,rgba(52,211,153,0.14),transparent_70%)]" />
          <h2 className="relative mx-auto max-w-3xl text-3xl font-semibold tracking-[-0.035em] md:text-5xl md:leading-[1.08]">Start auditing this month's invoices.</h2>
          <p className="relative mx-auto mt-5 max-w-2xl text-lg leading-8 text-white/60">Create a workspace, add your carriers and contracts, and import your first batch. You can invite your team when you are ready.</p>
          <div className="relative mt-10 flex flex-wrap justify-center gap-3">
            <Button variant="accent" size="lg" onClick={() => setMode("signup")} icon={<ArrowRight className="h-4 w-4" />}>Create your workspace</Button>
            <button onClick={() => setMode("signin")} className={`inline-flex h-12 items-center rounded-xl border border-white/15 px-6 text-sm font-semibold text-white/90 hover:bg-white/[0.07] ${focusRing}`}>Sign in</button>
          </div>
          <p className="relative mt-8 text-sm text-white/50">
            Prefer to run it yourself? FreightFlow is open source.{" "}
            <a href={GITHUB_URL} target="_blank" rel="noreferrer" className={`inline-flex items-center gap-1.5 rounded font-semibold text-accent hover:underline ${focusRing}`}>
              <Github className="h-4 w-4" /> View the code on GitHub<span className="sr-only"> (opens in a new tab)</span>
            </a>
          </p>
        </section>
      </main>

      <footer className="border-t border-white/[0.06] px-5 py-12 text-sm text-white/45 lg:px-8">
        <div className="mx-auto grid max-w-6xl gap-8 md:grid-cols-[1fr_auto_1fr] md:items-center">
          <span className="flex items-center gap-2.5">
            <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent text-accent-ink"><Truck className="h-3.5 w-3.5" /></span>
            <strong className="font-semibold text-white/85">FreightFlow</strong>
          </span>
          <nav className="flex flex-wrap gap-x-6 gap-y-2" aria-label="Footer">
            {navLinks.map(([target, label]) => <a key={target} href={`#${target}`} className={`rounded hover:text-white ${focusRing}`}>{label}</a>)}
          </nav>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 md:justify-self-end">
            <a href={`mailto:${CONTACT_EMAIL}`} className={`rounded hover:text-white ${focusRing}`}>{CONTACT_EMAIL}</a>
            <a href={GITHUB_URL} target="_blank" rel="noreferrer" className={`inline-flex items-center gap-1.5 rounded text-white/70 hover:text-white ${focusRing}`}>
              <Github className="h-4 w-4" /> GitHub<span className="sr-only"> (opens in a new tab)</span>
            </a>
          </div>
        </div>
        <div className="mx-auto mt-8 flex max-w-6xl flex-col gap-2 border-t border-white/[0.06] pt-6 text-xs text-white/35 sm:flex-row sm:justify-between">
          <p>© {new Date().getFullYear()} FreightFlow · Freight invoice audit for Indian shippers</p>
          <p>Open source under the <a href={`${GITHUB_URL}/blob/main/LICENSE`} target="_blank" rel="noreferrer" className={`rounded underline decoration-white/20 underline-offset-2 hover:text-white ${focusRing}`}>AGPL-3.0 license</a></p>
        </div>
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

function SectionIntro({ eyebrow, title, text }: { eyebrow: string; title: string; text?: string }) {
  return (
    <div className="mx-auto max-w-3xl text-center">
      <p className="text-xs font-bold uppercase tracking-[0.22em] text-accent">{eyebrow}</p>
      <h2 className="mt-4 text-3xl font-semibold tracking-[-0.035em] md:text-5xl md:leading-[1.08]">{title}</h2>
      {text ? <p className="mx-auto mt-5 max-w-2xl text-lg leading-8 text-white/60">{text}</p> : null}
    </div>
  );
}

/** One section of the dark page; neighbouring bands alternate a slightly raised tone. */
function Band({ id, tone, children }: { id: string; tone?: "raised"; children: ReactNode }) {
  return (
    <section id={id} className={`scroll-mt-16 border-t border-white/[0.06] px-5 py-24 lg:px-8 lg:py-32 ${tone === "raised" ? "bg-forest-900/70" : ""}`}>
      {children}
    </section>
  );
}

const CONTACT_EMAIL = "joshismit2812@gmail.com";
const GITHUB_URL = "https://github.com/smitzo/Finance_Agent";

const navLinks: Array<[string, string]> = [["product", "Product"], ["how-it-works", "How it works"], ["security", "Security"], ["faq", "FAQ"], ["contact", "Contact"]];

const heroPoints = ["Contract, shipment and BOL matching", "Reviewer approval for every exception", "Full audit trail"];

const facts: Array<[string, string]> = [
  ["7 checks", "on every invoice: rate, minimum, fuel, GST, total, duplicate, weight"],
  ["3-way match", "contract, shipment and proof of delivery"],
  ["Every decision", "recorded with its evidence and who made it"],
];

const features = [
  { icon: Zap, title: "Contract-aware audit", text: "Rates, minimum charges, fuel surcharge revisions, GST slabs, totals, duplicates and billed weight against delivered weight, checked on every invoice." },
  { icon: ClipboardCheck, title: "An exceptions queue that sorts itself", text: "Held invoices are ranked by risk and age, with the reason, the evidence and one-click approve, dispute or reject." },
  { icon: Gavel, title: "Disputes and credit notes", text: "Send overcharges back, record the credit note or withdrawal, and see what each dispute recovered." },
  { icon: ListChecks, title: "Bulk actions and filters", text: "Filter any list by date, carrier and status, then approve, re-audit or update many records at once." },
  { icon: FileSpreadsheet, title: "Import from your ERP", text: "Enter invoices by hand or import CSV and JSON batches; export the approved list for your payment run." },
  { icon: BarChart3, title: "Analytics that finance trusts", text: "Billed, approved, held and recovered value by month, carrier and lane, with the reasons invoices are held." },
];

const steps: Array<[string, string, string]> = [
  ["01", "Add your master data", "Carriers, contracts with rate cards, shipments and bills of lading."],
  ["02", "Send in invoices", "Enter one at a time, or import a CSV or JSON file from your ERP."],
  ["03", "Let the audit run", "Clean invoices are approved; exceptions wait for a reviewer with the evidence."],
  ["04", "Resolve and pay", "Dispute overcharges, record credit notes and export what you owe."],
];

const controls = [
  { icon: Users, title: "Approval controls", text: "Only the reviewers you choose can release a held invoice or settle a dispute. The API enforces each permission, not just the screen." },
  { icon: KeyRound, title: "Single sign-on", text: "Connect your OpenID Connect provider and require it for your team. Multi-factor authentication stays with your provider." },
  { icon: Building2, title: "Isolated workspaces", text: "Every query is scoped to your workspace. Sessions are bound to it, so no request can reach another company's data." },
  { icon: History, title: "Complete audit trail", text: "Each check, decision, correction and dispute is stored with its time and the person or rule that made it." },
  { icon: Gauge, title: "Abuse protection", text: "Sign-in throttling, per-client rate limits and request size caps protect your workspace and the service." },
  { icon: ShieldCheck, title: "Your data, exportable", text: "Export invoices, approvals and analytics to CSV whenever you need them for your auditors or ERP." },
];

const faqs: Array<[string, string]> = [
  ["Does AI decide what we pay?", "No. Every amount is checked by deterministic rules against your contract and delivery records. AI is used only to match a misspelt carrier name or to choose between two contracts that cover the same lane, and only from the options your data allows."],
  ["What do we need to get started?", "Your carriers, their contracts with rate cards, and the shipments and bills of lading the invoices refer to. You can add them in the app; invoices can be entered by hand or imported as CSV or JSON."],
  ["Who can approve a held invoice?", "The reviewers you choose. You decide what each person can do when you invite them, and every decision is recorded with the reviewer's name and note."],
  ["What happens to an overcharge?", "The invoice is held or disputed with the exact finding, for example GST at 18% on a 12% contract. When the carrier issues a credit note or withdraws the invoice, you record it and the recovered amount shows in Analytics."],
  ["Can our auditors see the evidence?", "Yes. Invite them with read-only access: every invoice shows the contract row, shipment, delivery records and the full decision history."],
  ["Can we try it before adding our data?", SHOW_DEMO_LOGIN
    ? "Yes. Run the sample audit above, or sign in with demo / demo to explore a shared workspace of sample carriers and invoices. It is reset to fresh data every few hours."
    : "Yes. The sample audit above runs the same checks on seven invoices from four carriers. When you create a workspace, start with one carrier and a week of its invoices."],
];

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
        New to FreightFlow? <button onClick={onSwitch} className="font-semibold text-emerald-700 hover:underline dark:text-accent">Create a workspace</button>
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
          <span className="shrink-0 font-semibold text-emerald-700 dark:text-accent">Fill in</span>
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
        Already have an account? <button type="button" onClick={onSwitch} className="font-semibold text-emerald-700 hover:underline dark:text-accent">Sign in</button>
      </p>
    </form>
  );
}

function ProductPreview() {
  return (
    <div className="relative" aria-hidden>
      <div className="absolute -inset-16 rounded-full bg-accent/[0.05] blur-3xl" />
      <div className="relative overflow-hidden rounded-[28px] border border-white/10 bg-forest-900 p-3 shadow-[0_40px_120px_rgba(0,0,0,.45)]">
        <div className="rounded-[22px] bg-[#f7f9f8] p-5 text-slate-900">
          <div className="flex items-center justify-between border-b border-slate-200 pb-4">
            <div><p className="text-[10px] font-bold uppercase tracking-[0.18em] text-emerald-700">Overview</p><h2 className="mt-1 text-lg font-semibold">This month</h2></div>
            <div className="flex items-center gap-2 rounded-full bg-emerald-50 px-3 py-1 text-[10px] font-semibold text-emerald-700"><span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Auditing</div>
          </div>
          <div className="mt-4 grid grid-cols-3 gap-3">
            {[["Billed", "₹76.3L", "370 invoices"], ["Held for review", "₹4.1L", "38 exceptions"], ["Recovered", "₹1.9L", "credit notes"]].map(([label, value, note]) => (
              <div key={label} className="rounded-xl border border-line bg-white p-3"><p className="text-[9px] uppercase tracking-wide text-slate-400">{label}</p><p className="mt-2 text-lg font-semibold sm:text-xl">{value}</p><p className="mt-1 text-[9px] text-emerald-600">{note}</p></div>
            ))}
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-[1.35fr_.65fr]">
            <div className="rounded-xl border border-line bg-white p-4">
              <div className="flex items-center justify-between"><p className="text-xs font-semibold">Daily intake</p><BarChart3 className="h-4 w-4 text-emerald-700" /></div>
              <div className="mt-5 flex h-24 items-end gap-1.5">{[42, 68, 54, 80, 64, 91, 76, 96, 82, 100, 70, 88].map((height, index) => <div key={index} className={`flex-1 rounded-t ${index === 11 ? "bg-forest-800" : "bg-emerald-100"}`} style={{ height: `${height}%` }} />)}</div>
            </div>
            <div className="rounded-xl bg-forest-850 p-4 text-white"><p className="text-[9px] uppercase tracking-wide text-white/45">Auto-approved</p><p className="mt-3 text-3xl font-semibold text-accent">91%</p><p className="text-[10px] text-white/50">of clean invoices</p></div>
          </div>
          <div className="mt-3 flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50 p-3">
            <div className="flex items-center gap-3"><span className="grid h-8 w-8 place-items-center rounded-lg bg-amber-100 text-amber-700"><FileSearch className="h-4 w-4" /></span><div><p className="text-xs font-semibold">GST charged at 18% on a 12% contract</p><p className="text-[9px] text-slate-500">KRW/25-26/00412 · ₹2,184 over</p></div></div>
            <span className="rounded-lg bg-white px-3 py-1.5 text-[9px] font-semibold shadow-sm">Review</span>
          </div>
        </div>
      </div>
      <div className="absolute -bottom-5 -left-6 hidden items-center gap-3 rounded-2xl border border-white/10 bg-forest-900 p-3 shadow-2xl sm:flex">
        <span className="grid h-9 w-9 place-items-center rounded-xl bg-emerald-400/15 text-emerald-300"><CheckCircle2 className="h-5 w-5" /></span>
        <div><p className="text-xs font-semibold">Invoice approved</p><p className="text-[10px] text-white/40">Matched contract and BOL</p></div>
      </div>
    </div>
  );
}
