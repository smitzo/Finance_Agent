import {
  BadgeCheck,
  BarChart3,
  Boxes,
  ChevronDown,
  ClipboardCheck,
  FileText,
  Gauge,
  Gavel,
  Handshake,
  Info,
  LogOut,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  Settings,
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
import { DATA_CHANGED_EVENT, METRICS_EVENT, api, workspaceMetricsAge, type MetricsEventDetail } from "../lib/api";
import { formatCompactCurrency } from "../lib/format";
import { roleLabels, type Permission } from "../lib/permissions";
import { href, navigate } from "../lib/router";
import { usePolling } from "../lib/useAsync";
import type { Metrics } from "../types";

type NavItem = {
  id: string;
  label: string;
  icon: typeof Gauge;
  /** A queue that needs a person: solid amber or rose count. */
  count?: (metrics: Metrics | null) => number | undefined;
  tone?: "warn" | "danger";
  /** A plain running total, shown muted. */
  total?: (metrics: Metrics | null) => number | undefined;
  /** One line of money and age under a queue. */
  meta?: (metrics: Metrics) => string | null;
  permission?: Permission;
};

type NavGroup = { id: string; label?: string; collapsible?: boolean; items: NavItem[] };

function age(hours: number): string {
  return hours < 24 ? `${Math.max(1, Math.round(hours))} h` : `${Math.round(hours / 24)} d`;
}

const reviewCount = (m: Metrics | null) => (m ? (m.by_status.awaiting_review ?? 0) + (m.by_status.failed ?? 0) : undefined);

const navGroups: NavGroup[] = [
  {
    id: "home",
    items: [
      { id: "overview", label: "Overview", icon: Gauge },
      { id: "analytics", label: "Analytics", icon: BarChart3 },
    ],
  },
  {
    id: "audit",
    label: "Audit",
    items: [
      { id: "invoices", label: "All invoices", icon: FileText, total: (m) => m?.total_bills },
      {
        id: "exceptions",
        label: "Exceptions",
        icon: ClipboardCheck,
        tone: "warn",
        count: reviewCount,
        meta: (m) => {
          const held = m.held_value - (m.disputed_value ?? 0);
          if (!reviewCount(m)) return null;
          const oldest = m.oldest_review_age_hours != null ? ` · oldest ${age(m.oldest_review_age_hours)}` : "";
          return `${formatCompactCurrency(held)} held${oldest}`;
        },
      },
      {
        id: "disputes",
        label: "Disputes",
        icon: Gavel,
        tone: "danger",
        count: (m) => m?.by_status.disputed,
        meta: (m) => (m.by_status.disputed && m.disputed_value != null ? `${formatCompactCurrency(m.disputed_value)} in dispute` : null),
      },
      { id: "approved", label: "Approved", icon: BadgeCheck, total: (m) => m?.by_status.approved },
    ],
  },
  {
    id: "master",
    label: "Master data",
    collapsible: true,
    items: [
      { id: "carriers", label: "Carriers", icon: Truck },
      { id: "contracts", label: "Contracts", icon: Handshake },
      { id: "shipments", label: "Shipments", icon: Boxes },
    ],
  },
];

const footerItems: NavItem[] = [
  { id: "team", label: "Team", icon: Users, permission: "team:manage" },
  { id: "settings", label: "Settings", icon: Settings },
];

/** A UI preference kept in this browser. */
function useStoredFlag(key: string, initial: boolean): [boolean, (value: boolean) => void] {
  const [value, setValue] = useState(() => {
    const stored = localStorage.getItem(key);
    return stored == null ? initial : stored === "1";
  });
  const update = (next: boolean) => {
    setValue(next);
    localStorage.setItem(key, next ? "1" : "0");
  };
  return [value, update];
}

/** Typing N anywhere but a form field opens a new invoice. */
function useNewInvoiceShortcut(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "n" || event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest("input, textarea, select, [contenteditable=true], [role=dialog]")) return;
      event.preventDefault();
      navigate("intake");
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [enabled]);
}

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
  ok: { label: "Audits running", dot: "bg-emerald-400", text: "Every check runs as invoices arrive." },
  degraded: { label: "Audits running", dot: "bg-amber-400", text: "Every invoice check runs; cross-shipment pattern checks are paused." },
  down: { label: "Can't reach the server", dot: "bg-rose-400", text: "Changes may not save. Retrying every minute." },
  unknown: { label: "Connecting", dot: "bg-slate-400", text: "Checking the audit service…" },
};

type AppLayoutProps = {
  active: string;
  children: ReactNode;
};

export function AppLayout({ active, children }: AppLayoutProps) {
  const { session, signOut, can } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [companyName, setCompanyName] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useStoredFlag("freightflow-sidebar-collapsed", false);
  const health = useSystemHealth();
  useNewInvoiceShortcut(can("bills:write"));

  const loadCounts = () => api.metrics().then(setMetrics).catch(() => undefined);
  const loadCompany = () => api.company().then((company) => setCompanyName(company?.display_name || company?.legal_name || null)).catch(() => undefined);
  // Counts follow any page's workspace metrics (METRICS_EVENT); the sidebar
  // only asks for them itself when nothing has fetched them recently.
  useEffect(() => {
    if (metrics === null || workspaceMetricsAge() > 5_000) void loadCounts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.tenantId, active]);
  useEffect(() => {
    const onMetrics = (event: Event) => {
      const { tenantId, metrics: next } = (event as CustomEvent<MetricsEventDetail>).detail;
      if (tenantId === session?.tenantId) setMetrics(next);
    };
    window.addEventListener(METRICS_EVENT, onMetrics);
    return () => window.removeEventListener(METRICS_EVENT, onMetrics);
  }, [session?.tenantId]);
  useEffect(() => {
    void loadCompany();
  }, [session?.tenantId]);
  usePolling(() => {
    if (workspaceMetricsAge() >= 15_000) void loadCounts();
  }, 20_000, true);

  // Refresh counts after any change: once shortly after it, and once more when
  // the worker has usually finished the audit or resumed review it queued.
  useEffect(() => {
    const timers: number[] = [];
    const onChange = () => {
      timers.splice(0).forEach((timer) => window.clearTimeout(timer));
      timers.push(window.setTimeout(() => void loadCounts(), 500), window.setTimeout(() => void loadCounts(), 4000));
      void loadCompany();
    };
    window.addEventListener(DATA_CHANGED_EVENT, onChange);
    return () => {
      window.removeEventListener(DATA_CHANGED_EVENT, onChange);
      timers.forEach((timer) => window.clearTimeout(timer));
    };
  }, []);

  useEffect(() => setMenuOpen(false), [active]);

  const sidebarProps = {
    active,
    metrics,
    health,
    company: companyName || session?.tenantId || "Workspace",
    role: session?.user ? roleLabels[session.user.role] ?? session.user.role : "",
    can,
  };

  return (
    <div className="min-h-screen bg-[#f4f7f6] text-slate-950 dark:bg-forest-950 dark:text-white">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[80] focus:rounded-lg focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:shadow">
        Skip to content
      </a>
      <div className={`lg:grid lg:min-h-screen ${collapsed ? "lg:grid-cols-[72px_1fr]" : "lg:grid-cols-[256px_1fr]"}`}>
        <aside className={`hidden bg-forest-950 text-white lg:sticky lg:top-0 lg:block lg:h-screen ${collapsed ? "px-3 py-4" : "p-4"}`}>
          <Sidebar {...sidebarProps} collapsed={collapsed} onToggleCollapse={() => setCollapsed(!collapsed)} />
        </aside>

        {menuOpen ? (
          <div className="fixed inset-0 z-50 bg-black/50 lg:hidden" onClick={() => setMenuOpen(false)}>
            <aside className="flex h-full w-[280px] max-w-[85vw] flex-col bg-forest-950 p-4 text-white shadow-2xl" onClick={(event) => event.stopPropagation()}>
              <button onClick={() => setMenuOpen(false)} aria-label="Close menu" className={`mb-2 ml-auto grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-white/10 ${focusRing}`}>
                <X className="h-4 w-4" />
              </button>
              <Sidebar {...sidebarProps} collapsed={false} />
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

type SidebarProps = {
  active: string;
  metrics: Metrics | null;
  health: Health;
  company: string;
  role: string;
  can: (permission: Permission) => boolean;
  collapsed: boolean;
  /** Absent in the mobile drawer, which is always full width. */
  onToggleCollapse?: () => void;
};

function Sidebar({ active, metrics, health, company, role, can, collapsed, onToggleCollapse }: SidebarProps) {
  const [masterOpen, setMasterOpen] = useStoredFlag("freightflow-nav-master-open", true);
  const visible = (items: NavItem[]) => items.filter((item) => !item.permission || can(item.permission));

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col">
      <div className={`flex items-center gap-2.5 border-b border-white/[0.08] pb-4 ${collapsed ? "flex-col" : "px-1 pt-1"}`}>
        <a href={href("overview")} aria-label={collapsed ? `${company}, overview` : undefined} className={`grid h-9 w-9 shrink-0 place-items-center rounded-[10px] bg-accent text-accent-ink ${focusRing}`}>
          <Truck className="h-[18px] w-[18px]" />
        </a>
        {collapsed ? null : (
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-semibold">{company}</span>
            <span className="block truncate text-[11.5px] text-white/50">{role || "FreightFlow"}</span>
          </span>
        )}
        {onToggleCollapse ? (
          <button
            onClick={onToggleCollapse}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg text-white/45 hover:bg-white/[0.07] hover:text-white ${focusRing}`}
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        ) : null}
      </div>

      {can("bills:write") ? (
        <a
          href={href("intake")}
          aria-current={active === "intake" ? "page" : undefined}
          aria-label={collapsed ? "New invoice (N)" : undefined}
          title="New invoice (N)"
          className={`relative mt-4 flex h-10 shrink-0 items-center justify-center gap-2 rounded-[11px] bg-accent text-sm font-bold text-accent-ink transition hover:bg-accent-hover ${active === "intake" ? "ring-2 ring-accent/40 ring-offset-2 ring-offset-forest-950" : ""} ${focusRing}`}
        >
          <Plus className="h-4 w-4" />
          {collapsed ? null : (
            <>
              New invoice
              <kbd className="absolute right-2.5 hidden rounded-md border border-accent-ink/25 px-1.5 font-sans text-[11px] font-semibold lg:block">N</kbd>
            </>
          )}
        </a>
      ) : null}

      <nav className="-mx-1 mt-3 grid min-h-0 flex-1 content-start gap-1 overflow-y-auto px-1 pb-4" aria-label="Main">
        {navGroups.map((group) => {
          const items = visible(group.items);
          if (!items.length) return null;
          const holdsActive = items.some((item) => item.id === active);
          const open = !group.collapsible || collapsed || masterOpen || holdsActive;
          return (
            <div key={group.id} className={group.label ? (collapsed ? "mt-2 border-t border-white/[0.08] pt-2" : "mt-3") : undefined}>
              {group.label && !collapsed ? (
                group.collapsible ? (
                  <button
                    onClick={() => setMasterOpen(!open)}
                    aria-expanded={open}
                    disabled={holdsActive}
                    className={`mb-1 flex w-full items-center rounded-md px-3 py-1 text-[11px] font-bold uppercase tracking-[0.08em] text-white/40 enabled:hover:text-white/70 ${focusRing}`}
                  >
                    {group.label}
                    <ChevronDown className={`ml-auto h-3.5 w-3.5 transition motion-reduce:transition-none ${open ? "" : "-rotate-90"}`} />
                  </button>
                ) : (
                  <p className="mb-1 px-3 py-1 text-[11px] font-bold uppercase tracking-[0.08em] text-white/40">{group.label}</p>
                )
              ) : null}
              {open ? <div className="grid gap-0.5">{items.map((item) => <NavLink key={item.id} item={item} active={active} metrics={metrics} collapsed={collapsed} />)}</div> : null}
            </div>
          );
        })}
      </nav>

      <div className={`grid gap-0.5 border-t border-white/[0.08] pt-2 ${collapsed ? "justify-items-center" : ""}`}>
        {visible(footerItems).map((item) => <NavLink key={item.id} item={item} active={active} metrics={metrics} collapsed={collapsed} />)}
        <p className={`flex items-center gap-2 pt-2 text-xs text-white/55 ${collapsed ? "justify-center pb-1" : "px-3"}`} title={healthCopy[health].text}>
          <span className={`h-2 w-2 shrink-0 rounded-full ${healthCopy[health].dot}`} aria-hidden />
          <span className={collapsed ? "sr-only" : ""}>{healthCopy[health].label}<span className="sr-only">: {healthCopy[health].text}</span></span>
          {collapsed ? null : <Info className="ml-auto h-3.5 w-3.5 text-white/35" aria-hidden />}
        </p>
      </div>
    </div>
  );
}

function NavLink({ item, active, metrics, collapsed }: { item: NavItem; active: string; metrics: Metrics | null; collapsed: boolean }) {
  const Icon = item.icon;
  const selected = active === item.id;
  const count = item.count?.(metrics);
  const total = item.total?.(metrics);
  const meta = !collapsed && metrics && count ? item.meta?.(metrics) : null;
  const pill = item.tone === "danger" ? "bg-rose-400 text-rose-950" : "bg-amber-400 text-amber-950";
  const label = count ? `${item.label}, ${count} waiting` : item.label;
  return (
    <a
      href={href(item.id)}
      aria-current={selected ? "page" : undefined}
      aria-label={collapsed ? label : undefined}
      title={collapsed ? label : undefined}
      className={`relative flex items-center rounded-[9px] text-sm font-medium transition ${focusRing} ${collapsed ? "h-10 w-11 justify-center" : "gap-3 px-3 py-2"} ${
        selected ? "bg-white/[0.08] text-white" : "text-white/70 hover:bg-white/[0.06] hover:text-white"
      }`}
    >
      {selected && !collapsed ? <span className="absolute -left-1 bottom-2 top-2 w-[3px] rounded-r bg-accent" aria-hidden /> : null}
      <Icon className={`h-[17px] w-[17px] shrink-0 ${selected ? "text-accent" : ""}`} />
      {collapsed ? (
        count ? <span className={`absolute right-0 top-0.5 rounded-full px-1.5 text-[10px] font-extrabold leading-[15px] tabular-nums ${pill}`} aria-hidden>{count}</span> : null
      ) : (
        <>
          <span className="min-w-0 flex-1">
            <span className="block truncate">{item.label}</span>
            {meta ? <span className={`block truncate text-[11px] ${selected ? "text-white/60" : "text-white/45"}`}>{meta}</span> : null}
          </span>
          {count ? (
            <span className={`min-w-6 shrink-0 rounded-full px-2 py-0.5 text-center text-[11.5px] font-extrabold tabular-nums ${pill}`}>{count}</span>
          ) : total ? (
            <span className="shrink-0 text-xs tabular-nums text-white/35">{total.toLocaleString("en-IN")}</span>
          ) : null}
        </>
      )}
    </a>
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
    <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200/80 bg-white/90 px-4 py-2.5 backdrop-blur-xl dark:border-white/10 dark:bg-forest-950/90 md:px-6">
      <button onClick={onMenu} aria-label="Open menu" className={`grid h-10 w-10 place-items-center rounded-xl text-slate-600 hover:bg-slate-100 dark:text-zinc-300 dark:hover:bg-white/10 lg:hidden ${focusRing}`}>
        <Menu className="h-5 w-5" />
      </button>
      <form onSubmit={search} role="search" className="relative min-w-0 flex-1">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          className="h-10 w-full max-w-lg rounded-xl border border-transparent bg-slate-100/80 pl-9 pr-3 text-sm outline-none transition placeholder:text-slate-400 focus:border-emerald-500 focus:bg-white focus:ring-2 focus:ring-emerald-500/20 dark:bg-white/[0.06] dark:focus:border-accent/50 dark:focus:bg-white/[0.08]"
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
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-forest-800 text-xs font-bold text-accent">{initials}</span>
          <span className="hidden text-xs leading-4 sm:block">
            <strong className="block max-w-[160px] truncate font-semibold">{user?.display_name || user?.username}</strong>
            <span className="text-slate-500 dark:text-zinc-400">{user ? roleLabels[user.role] ?? user.role : ""}</span>
          </span>
          <ChevronDown className="hidden h-3.5 w-3.5 text-slate-400 sm:block" />
        </button>
        {userMenu ? (
          <div role="menu" className="absolute right-0 mt-2 w-64 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl dark:border-white/10 dark:bg-forest-900">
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
