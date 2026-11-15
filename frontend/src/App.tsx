import { ShieldX } from "lucide-react";
import { useEffect, type ReactElement } from "react";
import { Card } from "./components/ui/Card";
import { EmptyState } from "./components/ui/States";
import { useAuth } from "./context/AuthContext";
import { AuthScreen } from "./features/auth/AuthScreen";
import { AppLayout } from "./layout/AppLayout";
import type { Permission } from "./lib/permissions";
import { href, useRoute } from "./lib/router";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { ApprovedPage } from "./pages/ApprovedPage";
import { CarriersPage } from "./pages/CarriersPage";
import { ContractsPage } from "./pages/ContractsPage";
import { DemoPage } from "./pages/DemoPage";
import { DisputesPage } from "./pages/DisputesPage";
import { ExceptionsPage } from "./pages/ExceptionsPage";
import { IntakePage } from "./pages/IntakePage";
import { InvoiceDetailPage } from "./pages/InvoiceDetailPage";
import { InvoicesPage } from "./pages/InvoicesPage";
import { OverviewPage } from "./pages/OverviewPage";
import { SettingsPage } from "./pages/SettingsPage";
import { ShipmentDetailPage } from "./pages/ShipmentDetailPage";
import { ShipmentsPage } from "./pages/ShipmentsPage";
import { TeamPage } from "./pages/TeamPage";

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
    return <DemoPage standalone onBack={() => (window.location.hash = session ? href("overview") : "")} />;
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
        {page}
      </div>
    </AppLayout>
  );
}
