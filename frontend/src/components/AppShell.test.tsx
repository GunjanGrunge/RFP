import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AppShell, type NavItem } from "./AppShell";
import type { StepItem } from "./Stepper";

function nav(): NavItem[] {
  return [
    { id: "dashboard", label: "Dashboard", href: "#/" },
    { id: "rfps", label: "RFPs", href: "#/rfps" },
    { id: "templates", label: "Templates", href: "#/templates" },
    { id: "approvals", label: "Approvals", href: "#/approvals" },
  ];
}
function steps(): StepItem[] {
  return [
    { id: "upload", label: "Upload requirements", state: "done" },
    { id: "summary", label: "Review summary", state: "current" },
    { id: "template", label: "Select template", state: "upcoming" },
  ];
}

describe("AppShell", () => {
  it("has header, nav, main landmarks and a skip link to main", () => {
    render(
      <AppShell nav={nav()} activeNav="rfps" header={{ title: "RFPs" }}>
        <p>content</p>
      </AppShell>,
    );
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    const main = screen.getByRole("main");
    expect(main).toHaveTextContent("content");
    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveAttribute("href", `#${main.id}`);
    expect(main.id).not.toBe("");
  });

  it("skip link is the first tab stop and moves focus to main", async () => {
    render(
      <AppShell nav={nav()} activeNav="rfps" header={{ title: "RFPs" }}>
        <button>inside</button>
      </AppShell>,
    );
    await userEvent.tab();
    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByRole("main")).toHaveFocus();
    expect(window.location.hash).toBe("");
  });

  it("marks the active nav item with aria-current=page and no other", () => {
    render(
      <AppShell nav={nav()} activeNav="templates" header={{ title: "Templates" }}>
        x
      </AppShell>,
    );
    const navEl = screen.getByRole("navigation", { name: "Main navigation" });
    const links = within(navEl).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["Dashboard", "RFPs", "Templates", "Approvals"]);
    expect(links.filter((l) => l.getAttribute("aria-current") === "page").map((l) => l.textContent)).toEqual([
      "Templates",
    ]);
    expect(within(navEl).getByRole("link", { name: "RFPs" })).toHaveAttribute("href", "#/rfps");
  });

  it("shows the stepper and the nav when steps are given", async () => {
    const onStepClick = vi.fn();
    render(
      <AppShell nav={nav()} steps={steps()} onStepClick={onStepClick} header={{ title: "My RFP" }}>
        x
      </AppShell>,
    );
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    const stepsNav = screen.getByRole("navigation", { name: "RFP steps" });
    expect(within(stepsNav).getByText("Select template")).toBeInTheDocument();
    expect(within(stepsNav).getByText("Review summary").closest("[aria-current]")).toHaveAttribute(
      "aria-current",
      "step",
    );
    await userEvent.click(within(stepsNav).getByRole("button", { name: /Upload requirements/ }));
    expect(onStepClick).toHaveBeenCalledWith("upload");
  });

  it("renders title as the h1, subtitle, status badge and right slot in the header", () => {
    render(
      <AppShell
        nav={nav()}
        activeNav="rfps"
        header={{ title: "Acme RFP", subtitle: "12 slides", status: "in_review", right: <button>Export</button> }}
      >
        x
      </AppShell>,
    );
    const header = screen.getByRole("banner");
    expect(within(header).getByRole("heading", { level: 1, name: "Acme RFP" })).toBeInTheDocument();
    expect(within(header).getByText("12 slides")).toBeInTheDocument();
    expect(within(header).getByText("In review")).toBeInTheDocument();
    expect(within(header).getByRole("button", { name: "Export" })).toBeInTheDocument();
  });

  it("does not crash with only required props", () => {
    render(
      <AppShell nav={[]} header={{ title: "Only" }}>
        {null}
      </AppShell>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Only" })).toBeInTheDocument();
    expect(screen.queryByText("In review")).toBeNull();
  });

  it("does not steal focus on first render but focuses the heading when the title changes", () => {
    const { rerender } = render(
      <AppShell nav={nav()} activeNav="rfps" header={{ title: "RFPs" }}>
        x
      </AppShell>,
    );
    const h1 = screen.getByRole("heading", { level: 1 });
    expect(h1).not.toHaveFocus();
    rerender(
      <AppShell nav={nav()} activeNav="templates" header={{ title: "Templates" }}>
        x
      </AppShell>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Templates" })).toHaveFocus();
  });

  it("does not move focus when only the subtitle changes", () => {
    const { rerender } = render(
      <AppShell nav={nav()} header={{ title: "A", subtitle: "one" }}>
        <button>b</button>
      </AppShell>,
    );
    screen.getByRole("button", { name: "b" }).focus();
    rerender(
      <AppShell nav={nav()} header={{ title: "A", subtitle: "two" }}>
        <button>b</button>
      </AppShell>,
    );
    expect(screen.getByRole("button", { name: "b" })).toHaveFocus();
  });

  it("renders correctly under dark colour scheme (no JS branching on scheme)", () => {
    const original = window.matchMedia;
    window.matchMedia = ((q: string) => ({
      matches: q.includes("dark"),
      media: q,
      addEventListener() {},
      removeEventListener() {},
      addListener() {},
      removeListener() {},
      dispatchEvent: () => false,
      onchange: null,
    })) as typeof window.matchMedia;
    try {
      render(
        <AppShell nav={nav()} activeNav="dashboard" header={{ title: "Dark", status: "final" }}>
          x
        </AppShell>,
      );
      expect(screen.getByText("Approved")).toBeInTheDocument();
    } finally {
      window.matchMedia = original;
    }
  });
});
