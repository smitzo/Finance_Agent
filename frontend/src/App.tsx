import { ShieldX } from "lucide-react";
import { Suspense, lazy, useEffect, type ReactElement } from "react";
import { Card } from "./components/ui/Card";
import { EmptyState, LoadingBlock } from "./components/ui/States";
import { useAuth } from "./context/AuthContext";
import { AuthScreen } from "./features/auth/AuthScreen";
import { AppLayout } from "./layout/AppLayout";
import type { Permission } from "./lib/permissions";
import { href, useRoute } from "./lib/router";

// Pages load on first visit, so the signed-out landing page downloads only what it shows.
const AnalyticsPage = lazy(() => import("./pages/AnalyticsPage").then((m) => ({ default: m.AnalyticsPage })));
const ApprovedPage = lazy(() => import("./pages/ApprovedPage").then((m) => ({ default: m.ApprovedPage })));
const CarriersPage = lazy(() => import("./pages/CarriersPage").then((m) => ({ default: m.CarriersPage })));
const ContractsPage = lazy(() => import("./pages/ContractsPage").then((m) => ({ default: m.ContractsPage })));
const DemoPage = lazy(() => import("./pages/DemoPage").then((m) => ({ default: m.DemoPage })));
const DisputesPage = lazy(() => import("./pages/DisputesPage").then((m) => ({ default: m.DisputesPage })));
const ExceptionsPage = lazy(() => import("./pages/ExceptionsPage").then((m) => ({ default: m.ExceptionsPage })));
const IntakePage = lazy(() => import("./pages/IntakePage").then((m) => ({ default: m.IntakePage })));
const InvoiceDetailPage = lazy(() => import("./pages/InvoiceDetailPage").then((m) => ({ default: m.InvoiceDetailPage })));
const InvoicesPage = lazy(() => import("./pages/InvoicesPage").then((m) => ({ default: m.InvoicesPage })));
const OverviewPage = lazy(() => import("./pages/OverviewPage").then((m) => ({ default: m.OverviewPage })));
const SettingsPage = lazy(() => import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));
const ShipmentDetailPage = lazy(() => import("./pages/ShipmentDetailPage").then((m) => ({ default: m.ShipmentDetailPage })));
const ShipmentsPage = lazy(() => import("./pages/ShipmentsPage").then((m) => ({ default: m.ShipmentsPage })));
const TeamPage = lazy(() => import("./pages/TeamPage").then((m) => ({ default: m.TeamPage })));

const titles: Record<string, string> = {
  overview: "Overview",
  intake: "Intake",
  invoices: "Invoices",
  exceptions: "Exceptions",
  disputes: "Disputes",
  approved: "Approved",
  carriers: "Carriers",
  contracts: "Contracts",
  shipments: "Shipments",
  analytics: "Analytics",
  team: "Team",
  settings: "Settings",
  walkthrough: "Interactive demo",
};

function Forbidden() {
  return (
    <Card>
      <EmptyState icon={<ShieldX className="h-5 w-5" />} title="You do not have access to this page" description="Ask a workspace admin to change your role." action={<a className="text-sm font-semibold text-emerald-700 dark:text-[#d8ff5f]" href={href("overview")}>Back to overview</a>} />
    </Card>
  );
}

export function App() {
  const { session, can } = useAuth();
  const route = useRoute();
  const [section = "overview", id] = route.segments;

  useEffect(() => {
    const title = route.demo ? "Interactive demo" : session ? titles[section] ?? "FreightFlow" : "Freight audit control tower";
    document.title = `${title} | FreightFlow AI`;
  }, [route.demo, section, session]);

  if (route.demo) {
    return (
      <Suspense fallback={<div className="min-h-screen bg-[#07110f]" aria-busy="true" />}>
        <DemoPage standalone onBack={() => (window.location.hash = session ? href("overview") : "")} />
      </Suspense>
    );
  }

  if (!session) {
    return (
      <AuthScreen
        initialMode={section === "signup" ? "signup" : section === "signin" || section === "sso" ? "signin" : null}
        ssoTicket={section === "sso" ? route.params.get("ticket") : null}
        ssoError={section === "signin" ? route.params.get("sso_error") : null}
      />
    );
  }

  const guard = (permission: Permission, element: ReactElement) => (can(permission) ? element : <Forbidden />);

  let page: ReactElement;
  switch (section) {
    case "intake":
      page = guard("bills:write", <IntakePage params={route.params} />);
      break;
    case "invoices":
      page = id ? <InvoiceDetailPage billId={id} /> : <InvoicesPage params={route.params} />;
      break;
    case "exceptions":
      page = <ExceptionsPage params={route.params} />;
      break;
    case "disputes":
      page = <DisputesPage />;
      break;
    case "approved":
      page = <ApprovedPage />;
      break;
    case "carriers":
      page = <CarriersPage />;
      break;
    case "contracts":
      page = <ContractsPage params={route.params} />;
      break;
    case "shipments":
      page = id ? <ShipmentDetailPage shipmentId={id} /> : <ShipmentsPage params={route.params} />;
      break;
    case "analytics":
      page = <AnalyticsPage />;
      break;
    case "team":
      page = guard("team:manage", <TeamPage />);
      break;
    case "settings":
      page = <SettingsPage params={route.params} />;
      break;
    case "walkthrough":
      page = <DemoPage />;
      break;
    default:
      page = <OverviewPage />;
  }

  return (
    <AppLayout active={titles[section] ? section : "overview"}>
      <div key={`${section}/${id ?? ""}`} className="grid gap-6">
        <Suspense fallback={<Card><LoadingBlock rows={8} /></Card>}>{page}</Suspense>
      </div>
    </AppLayout>
  );
}
