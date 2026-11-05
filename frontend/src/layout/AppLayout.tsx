import {
  BarChart3,
  Boxes,
  CheckCheck,
  ChevronDown,
  ClipboardCheck,
  FileInput,
  FileText,
  FlaskConical,
  Gauge,
  Handshake,
  LogOut,
  Menu,
  Moon,
  Search,
  Settings,
  ShieldAlert,
  Sun,
  Truck,
  Users,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ToastViewport } from "../components/common/ToastViewport";
import { focusRing } from "../components/ui/Button";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import { api } from "../lib/api";
import { roleLabels, type Permission } from "../lib/permissions";
import { href, navigate } from "../lib/router";
import { usePolling } from "../lib/useAsync";
import type { Metrics } from "../types";

type NavItem = {
  id: string;
  label: string;
  icon: typeof Gauge;
  count?: (metrics: Metrics | null) => number | undefined;
  tone?: "warn" | "danger";
  permission?: Permission;
};

const navGroups: Array<{ label: string; items: NavItem[] }> = [
  {
    label: "Workspace",
    items: [
      { id: "overview", label: "Overview", icon: Gauge },
      { id: "intake", label: "Intake", icon: FileInput, permission: "bills:write" },
      { id: "invoices", label: "Invoices", icon: FileText },
      {
        id: "exceptions",
        label: "Exceptions",
        icon: ClipboardCheck,
        tone: "warn",
        count: (m) => (m ? (m.by_status.awaiting_review ?? 0) + (m.by_status.failed ?? 0) : undefined),
      },
      { id: "disputes", label: "Disputes", icon: ShieldAlert, tone: "danger", count: (m) => m?.by_status.disputed },
      { id: "approved", label: "Approved", icon: CheckCheck },
    ],
  },
  {
    label: "Master data",
    items: [
      { id: "carriers", label: "Carriers", icon: Truck },
      { id: "contracts", label: "Contracts", icon: Handshake },
      { id: "shipments", label: "Shipments", icon: Boxes },
    ],
  },
  { label: "Insights", items: [{ id: "analytics", label: "Analytics", icon: BarChart3 }] },
  {
    label: "Admin",
    items: [
      { id: "team", label: "Team", icon: Users, permission: "team:manage" },
      { id: "settings", label: "Settings", icon: Settings },
    ],
  },
];

type Health = "ok" | "degraded" | "down" | "unknown";

function useSystemHealth(): Health {
  const [health, setHealth] = useState<Health>("unknown");
  const check = async () => {
    const [db, graph] = await Promise.allSettled([api.healthDb(), api.healthGraph()]);
    const dbOk = db.status === "fulfilled" && db.value.status === "ok";
    const graphOk = graph.status === "fulfilled" && graph.value.status === "ok";
    setHealth(dbOk && graphOk ? "ok" : dbOk ? "degraded" : "down");
  };
  useEffect(() => {
    void check();
  }, []);
  usePolling(() => void check(), 60_000, true);
  return health;
}

const healthCopy: Record<Health, { label: string; dot: string; text: string }> = {
  ok: { label: "All systems connected", dot: "bg-emerald-400", text: "Database and evidence graph respond." },
  degraded: { label: "Graph unavailable", dot: "bg-amber-400", text: "Audits continue from the database; graph anomalies are skipped." },
  down: { label: "API unreachable", dot: "bg-rose-400", text: "The database health check is failing." },
  unknown: { label: "Checking systems", dot: "bg-slate-400", text: "Contacting the API…" },
};

type AppLayoutProps = {
  active: string;
  children: ReactNode;
  /** Bumped by pages after mutations so counts refresh immediately. */
  refreshKey?: number;
};

export function AppLayout({ active, children, refreshKey = 0 }: AppLayoutProps) {
  const { session, signOut, can } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const health = useSystemHealth();

  const loadCounts = () => api.metrics().then(setMetrics).catch(() => undefined);
  useEffect(() => {
    void loadCounts();
  }, [session?.tenantId, refreshKey, active]);
  usePolling(() => void loadCounts(), 20_000, true);

  useEffect(() => setMenuOpen(false), [active]);

  const sidebar = (
    <div className="flex h-full flex-col">
      <a href={href("overview")} className={`flex items-center gap-3 rounded-xl px-2 py-2 ${focusRing}`}>
        <span className="relative grid h-10 w-10 place-items-center rounded-xl bg-[#d8ff5f] text-[#07110f]">
          <Truck className="h-5 w-5" />
        </span>
        <span>
          <span className="block text-[10px] font-semibold uppercase tracking-[0.24em] text-[#d8ff5f]">FreightFlow</span>
          <span className="block font-semibold tracking-tight">Audit control tower</span>
        </span>
      </a>

      <div className="mt-5 rounded-xl border border-white/10 bg-white/[0.05] px-3 py-2.5">
        <p className="text-[10px] uppercase tracking-[0.18em] text-white/40">Workspace</p>
        <p className="mt-0.5 truncate text-sm font-medium">{session?.tenantId}</p>
      </div>

      <nav className="mt-4 grid gap-4 overflow-y-auto pb-4" aria-label="Main">
        {navGroups.map((group) => {
          const items = group.items.filter((item) => !item.permission || can(item.permission));
          if (!items.length) return null;
          return (
            <div key={group.label}>
              <p className="mb-1.5 px-3 text-[10px] font-semibold uppercase tracking-[0.2em] text-white/35">{group.label}</p>
              <div className="grid gap-0.5">
                {items.map((item) => {
                  const Icon = item.icon;
                  const selected = active === item.id;
                  const count = item.count?.(metrics);
                  return (
                    <a
                      key={item.id}
                      href={href(item.id)}
                      aria-current={selected ? "page" : undefined}
                      className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${focusRing} ${
                        selected ? "bg-white text-[#07110f]" : "text-white/65 hover:bg-white/[0.07] hover:text-white"
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      <span className="flex-1">{item.label}</span>
                      {count ? (
                        <span
                          className={`min-w-6 rounded-full px-1.5 py-0.5 text-center text-[10px] font-semibold tabular-nums ${
                            item.tone === "danger" ? "bg-rose-400/20 text-rose-200" : "bg-amber-300/20 text-amber-200"
                          } ${selected ? "!bg-[#07110f] !text-[#d8ff5f]" : ""}`}
                        >
                          {count}
                        </span>
                      ) : null}
                    </a>
                  );
                })}
              </div>
            </div>
          );
        })}
        <div>
          <p className="mb-1.5 px-3 text-[10px] font-semibold uppercase tracking-[0.2em] text-white/35">Explore</p>
          <a
            href={href("walkthrough")}
            aria-current={active === "walkthrough" ? "page" : undefined}
            className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${focusRing} ${active === "walkthrough" ? "bg-white text-[#07110f]" : "text-white/65 hover:bg-white/[0.07] hover:text-white"}`}
          >
            <FlaskConical className="h-4 w-4" />
            <span className="flex-1">Interactive demo</span>
            <span className="rounded-full bg-[#d8ff5f]/15 px-2 py-0.5 text-[10px] text-[#d8ff5f]">Simulated</span>
          </a>
        </div>
      </nav>

      <div className="mt-auto rounded-xl border border-white/10 bg-white/[0.04] p-3" title={healthCopy[health].text}>
        <p className="flex items-center gap-2 text-xs font-medium text-white/80">
          <span className={`h-2 w-2 rounded-full ${healthCopy[health].dot}`} /> {healthCopy[health].label}
        </p>
        <p className="mt-1 text-[11px] leading-4 text-white/40">{healthCopy[health].text}</p>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[#f4f7f6] text-slate-950 dark:bg-[#07100e] dark:text-white">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[80] focus:rounded-lg focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:shadow">
        Skip to content
      </a>
      <div className="lg:grid lg:min-h-screen lg:grid-cols-[256px_1fr]">
        <aside className="hidden bg-[#07110f] p-4 text-white lg:sticky lg:top-0 lg:block lg:h-screen">{sidebar}</aside>

        {menuOpen ? (
          <div className="fixed inset-0 z-50 bg-black/50 lg:hidden" onClick={() => setMenuOpen(false)}>
            <aside className="h-full w-[280px] max-w-[85vw] bg-[#07110f] p-4 text-white shadow-2xl" onClick={(event) => event.stopPropagation()}>
              <button onClick={() => setMenuOpen(false)} aria-label="Close menu" className={`mb-2 ml-auto grid h-9 w-9 place-items-center rounded-lg bg-white/10 ${focusRing}`}>
                <X className="h-4 w-4" />
              </button>
              {sidebar}
            </aside>
          </div>
        ) : null}

        <div className="min-w-0">
          <TopBar onMenu={() => setMenuOpen(true)} theme={theme} toggleTheme={toggleTheme} onSignOut={signOut} />
          <main id="main" className="mx-auto max-w-[1480px] p-4 md:p-6 lg:p-8">{children}</main>
        </div>
      </div>
      <ToastViewport />
    </div>
  );
}

function TopBar({ onMenu, theme, toggleTheme, onSignOut }: { onMenu: () => void; theme: string; toggleTheme: () => void; onSignOut: () => Promise<void> }) {
  const { session } = useAuth();
  const [query, setQuery] = useState("");
  const [userMenu, setUserMenu] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!userMenu) return undefined;
    const close = (event: MouseEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setUserMenu(false);
    };
    const escape = (event: KeyboardEvent) => event.key === "Escape" && setUserMenu(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", escape);
    };
  }, [userMenu]);

  function search(event: FormEvent) {
    event.preventDefault();
    navigate("invoices", { q: query.trim() || undefined });
  }

  const user = session?.user;
  const initials = (user?.display_name || user?.username || "?")
    .split(/\s+/)
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  return (
    <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200/80 bg-white/90 px-4 py-2.5 backdrop-blur-xl dark:border-white/10 dark:bg-[#07100e]/90 md:px-6">
      <button onClick={onMenu} aria-label="Open menu" className={`grid h-10 w-10 place-items-center rounded-xl text-slate-600 hover:bg-slate-100 dark:text-zinc-300 dark:hover:bg-white/10 lg:hidden ${focusRing}`}>
        <Menu className="h-5 w-5" />
      </button>
      <form onSubmit={search} role="search" className="relative min-w-0 flex-1">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          className="h-10 w-full max-w-lg rounded-xl border border-transparent bg-slate-100/80 pl-9 pr-3 text-sm outline-none transition placeholder:text-slate-400 focus:border-emerald-500 focus:bg-white focus:ring-2 focus:ring-emerald-500/20 dark:bg-white/[0.06] dark:focus:border-[#d8ff5f]/50 dark:focus:bg-white/[0.08]"
          placeholder="Search invoices by number, carrier, lane or shipment…"
          aria-label="Search invoices"
        />
      </form>
      <button onClick={toggleTheme} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"} className={`grid h-10 w-10 place-items-center rounded-xl text-slate-600 hover:bg-slate-100 dark:text-zinc-300 dark:hover:bg-white/10 ${focusRing}`}>
        {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
      </button>
      <div className="relative" ref={menuRef}>
        <button
          onClick={() => setUserMenu((open) => !open)}
          aria-haspopup="menu"
          aria-expanded={userMenu}
          className={`flex items-center gap-2 rounded-xl p-1.5 text-left hover:bg-slate-100 dark:hover:bg-white/10 ${focusRing}`}
        >
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-[#173b33] text-xs font-bold text-[#d8ff5f]">{initials}</span>
          <span className="hidden text-xs leading-4 sm:block">
            <strong className="block max-w-[160px] truncate font-semibold">{user?.display_name || user?.username}</strong>
            <span className="text-slate-500 dark:text-zinc-400">{user ? roleLabels[user.role] ?? user.role : ""}</span>
          </span>
          <ChevronDown className="hidden h-3.5 w-3.5 text-slate-400 sm:block" />
        </button>
        {userMenu ? (
          <div role="menu" className="absolute right-0 mt-2 w-64 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl dark:border-white/10 dark:bg-[#0d1b18]">
            <div className="border-b border-slate-200 px-4 py-3 text-sm dark:border-white/10">
              <p className="font-semibold">{user?.display_name || user?.username}</p>
              <p className="truncate text-xs text-slate-500 dark:text-zinc-400">{user?.email || user?.username}</p>
              <p className="mt-2 text-xs text-slate-500 dark:text-zinc-400">
                {user ? roleLabels[user.role] ?? user.role : ""} · workspace <span className="font-medium text-slate-700 dark:text-zinc-200">{session?.tenantId}</span>
              </p>
            </div>
            <a role="menuitem" href={href("settings")} onClick={() => setUserMenu(false)} className="flex items-center gap-2 px-4 py-2.5 text-sm hover:bg-slate-50 focus-visible:bg-slate-50 focus-visible:outline-none dark:hover:bg-white/5">
              <Settings className="h-4 w-4" /> Workspace settings
            </a>
            <button role="menuitem" onClick={() => void onSignOut()} className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-sm text-rose-600 hover:bg-rose-50 focus-visible:bg-rose-50 focus-visible:outline-none dark:text-rose-300 dark:hover:bg-rose-400/10">
              <LogOut className="h-4 w-4" /> Sign out
            </button>
          </div>
        ) : null}
      </div>
    </header>
  );
}
