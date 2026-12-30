import { useEffect, useState } from "react";
import { api as defaultApi } from "./api/client";
import type { Api } from "./api/types";
import { AppShell } from "./components/AppShell";
import type { NavItem } from "./components/AppShell";
import { Dashboard } from "./pages/Dashboard";
import { RfpList } from "./pages/RfpList";
import { TemplateLibrary } from "./pages/TemplateLibrary";
import { ErrorBoundary, WorkflowPage } from "./pages/WorkflowPage";
import { formatRoute, useRoute } from "./router";
import type { Route } from "./router";

export { ErrorBoundary };

const NAV: NavItem[] = [
  { id: "dashboard", label: "Dashboard", href: formatRoute({ name: "dashboard" }) },
  { id: "rfps", label: "RFPs", href: formatRoute({ name: "rfps" }) },
  { id: "templates", label: "Templates", href: formatRoute({ name: "templates" }) },
  { id: "past-rfps", label: "Past RFPs", href: formatRoute({ name: "past-rfps" }) },
  { id: "library", label: "Library", href: formatRoute({ name: "library" }) },
  { id: "approvals", label: "Approvals", href: formatRoute({ name: "approvals" }) },
];

const PAGE_TITLES = {
  dashboard: "Dashboard",
  rfps: "RFPs",
  templates: "Templates",
  "past-rfps": "Past RFPs",
  library: "Library",
  approvals: "Approvals",
} as const;

function navigate(route: Route) {
  window.location.hash = formatRoute(route);
}

function ListPage({ api, name, epoch, onStartOver }: { api: Api; name: keyof typeof PAGE_TITLES; epoch: number; onStartOver: () => void }) {
  const title = PAGE_TITLES[name];
  const activeNav = name;
  useEffect(() => {
    document.title = `${title} - RFP Assistant`;
  }, [title]);

  const open = (rfpId: string) => navigate({ name: "rfp", rfpId });
  let page;
  if (name === "dashboard") page = <Dashboard api={api} onNavigate={navigate} />;
  else if (name === "rfps") page = <RfpList api={api} title="RFPs" onOpen={open} />;
  else if (name === "past-rfps") page = <RfpList api={api} title="Past RFPs" status="final" onOpen={open} />;
  else if (name === "approvals") page = <RfpList api={api} title="Approvals" status="in_review" onOpen={open} />;
  else if (name === "library")
    page = (
      <div className="library-collection">
        <RfpList api={api} title="Past RFPs" status="final" onOpen={open} />
        <TemplateLibrary api={api} />
      </div>
    );
  else page = <TemplateLibrary api={api} />;

  return (
    <AppShell
      nav={NAV}
      activeNav={activeNav}
      header={{
        title,
        right: (
          <a className="shell-create-rfp" href={formatRoute({ name: "new" })}>
            <span aria-hidden="true">+</span> New RFP
          </a>
        ),
      }}
    >
      <ErrorBoundary key={`${name}:${epoch}`} onReset={onStartOver}>
        {page}
      </ErrorBoundary>
    </AppShell>
  );
}

export function App({ api = defaultApi }: { api?: Api }) {
  const route = useRoute();
  const [epoch, setEpoch] = useState(0);

  // useRoute hands back a new object on every hashchange, so identify the page by value.
  const name = route.name;
  const rfpId = route.name === "rfp" ? route.rfpId : undefined;
  const pageKey = `${name}:${rfpId ?? ""}:${epoch}`;

  function startOver() {
    setEpoch((n) => n + 1);
    if (window.location.hash !== formatRoute({ name: "dashboard" })) navigate({ name: "dashboard" });
  }

  if (name === "new" || name === "rfp") {
    // The workflow draws its own shell (stepper rail) and its own error boundary around its content.
    return (
      <ErrorBoundary key={pageKey} onReset={startOver}>
        <WorkflowPage key={pageKey} api={api} rfpId={rfpId} />
      </ErrorBoundary>
    );
  }
  return <ListPage api={api} name={name} epoch={epoch} onStartOver={startOver} />;
}
