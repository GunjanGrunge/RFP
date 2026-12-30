import { useEffect, useRef, type ReactNode } from "react";
import type { RfpStatus } from "../api/types";
import { StatusBadge } from "./StatusBadge";
import { Stepper, type StepItem } from "./Stepper";

export type NavItem = {
  id: "dashboard" | "rfps" | "templates" | "past-rfps" | "library" | "approvals" | "settings";
  label: string;
  href?: string;
  disabled?: boolean;
};

export type AppShellHeader = {
  title: string;
  subtitle?: string;
  status?: RfpStatus;
  right?: ReactNode;
};

const NAV_PATHS: Record<NavItem["id"], string> = {
  dashboard: "M3 10.5 12 3l9 7.5M5.5 9v11h13V9M9 20v-6h6v6",
  rfps: "M6 3.5h8l4 4V20H6zM14 3.5V8h4M9 12h6M9 15.5h6",
  templates: "M4 5h16v14H4zM7 8h10M7 11h10M7 14h6",
  "past-rfps": "M4 5h16v14H4zM8 3v4M16 3v4M7 10h10M7 13h7",
  library: "M4 5h16v14H4zM8 9h8M8 12h8M8 15h5",
  approvals: "m5 12 4 4L19 6M4 3h16v18H4z",
  settings: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v3m0 14v3M4.9 4.9 7 7m10 10 2.1 2.1M2 12h3m14 0h3M4.9 19.1 7 17m10-10 2.1-2.1",
};

function NavIcon({ id }: { id: NavItem["id"] }) {
  return (
    <svg className="rail-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d={NAV_PATHS[id]} />
    </svg>
  );
}

export function AppShell({
  nav,
  activeNav,
  steps,
  responseViews,
  onStepClick,
  header,
  children,
}: {
  nav: NavItem[];
  activeNav?: NavItem["id"];
  steps?: StepItem[];
  responseViews?: ReactNode;
  onStepClick?: (id: string) => void;
  header: AppShellHeader;
  children?: ReactNode;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const previousTitle = useRef(header.title);

  // Move focus to the page heading when the page changes (not on first render,
  // and not when only the subtitle, status or right slot change).
  useEffect(() => {
    if (previousTitle.current !== header.title) {
      previousTitle.current = header.title;
      headingRef.current?.focus();
    }
  }, [header.title]);

  const navItems = Array.isArray(nav) ? nav : [];

  return (
    <div className="shell">
      <a
        className="skip-link"
        href="#main-content"
        onClick={(event) => {
          // The app routes on location.hash, so never let the skip link change it.
          event.preventDefault();
          mainRef.current?.focus();
        }}
      >
        Skip to main content
      </a>
      <header className="shell-header">
        <div className="shell-brand">
          <svg width="30" height="32" viewBox="0 0 30 32" fill="none" aria-hidden="true">
            <path d="M3 3h15l8 8v18H3z" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"/>
            <path d="M18 3v8h8M8 10h5M8 16h12M8 21h8" stroke="#a9cafc" strokeWidth="2" strokeLinecap="round"/>
          </svg>
          RFP Assistant
        </div>
        {steps && navItems.length > 0 && <nav className="workflow-topnav" aria-label="Main navigation">{navItems.map((item) => <a key={item.id} href={item.href}>{item.label}</a>)}</nav>}
        <div className="shell-title">
          <h1 ref={headingRef} tabIndex={-1}>
            {header.title}
          </h1>
          {header.status ? <StatusBadge status={header.status} /> : null}
          {header.subtitle ? <span className="shell-subtitle">{header.subtitle}</span> : null}
        </div>
        {header.right ? <div className="shell-right">{header.right}</div> : null}
      </header>
      <div className="shell-body">
        {responseViews ? (
          <nav className="shell-rail" aria-label="Approved response">
            <p className="workflow-rail-label">Approved response</p>
            {responseViews}
          </nav>
        ) : steps ? (
          <nav className="shell-rail" aria-label="RFP steps">
            <p className="workflow-rail-label">Response workflow</p>
            <Stepper steps={steps} onStepClick={onStepClick} />
          </nav>
        ) : (
          <nav className="shell-rail" aria-label="Main navigation">
            <ul className="rail-nav">
              {navItems.map((item) => (
                <li key={item.id}>
                  {item.disabled ? (
                    <span className="rail-link rail-link-disabled" aria-disabled="true">
                      <NavIcon id={item.id} />
                      {item.label}
                    </span>
                  ) : (
                    <a
                      className="rail-link"
                      href={item.href}
                      aria-current={item.id === activeNav ? "page" : undefined}
                    >
                      <NavIcon id={item.id} />
                      {item.label}
                    </a>
                  )}
                </li>
              ))}
            </ul>
          </nav>
        )}
        <main ref={mainRef} id="main-content" className="shell-main" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
