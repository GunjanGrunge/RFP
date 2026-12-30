import { useEffect, useState } from "react";

export type Route =
  | { name: "dashboard" }
  | { name: "rfps" }
  | { name: "templates" }
  | { name: "past-rfps" }
  | { name: "library" }
  | { name: "approvals" }
  | { name: "new" }
  | { name: "rfp"; rfpId: string };

const DASHBOARD: Route = { name: "dashboard" };
const SIMPLE = new Set(["rfps", "templates", "past-rfps", "library", "approvals", "new"]);

/** Unknown or malformed hashes fall back to the dashboard. */
export function parseRoute(hash: string): Route {
  let h = typeof hash === "string" ? hash : "";
  if (h.startsWith("#")) h = h.slice(1);
  const q = h.search(/[?#]/);
  if (q >= 0) h = h.slice(0, q);
  if (!h.startsWith("/")) return { ...DASHBOARD };
  const parts = h.slice(1).split("/");
  if (parts.length === 2 && parts[1] === "" && SIMPLE.has(parts[0])) parts.pop();
  if (parts.length === 1) {
    if (parts[0] === "") return { ...DASHBOARD };
    if (SIMPLE.has(parts[0])) return { name: parts[0] } as Route;
    return { ...DASHBOARD };
  }
  if (parts.length === 2 && parts[0] === "rfp" && parts[1] !== "") {
    try {
      const rfpId = decodeURIComponent(parts[1]);
      if (rfpId) return { name: "rfp", rfpId };
    } catch {
      /* malformed escape */
    }
  }
  return { ...DASHBOARD };
}

export function formatRoute(route: Route): string {
  switch (route.name) {
    case "dashboard":
      return "#/";
    case "rfp":
      return `#/rfp/${encodeURIComponent(route.rfpId)}`;
    default:
      return `#/${route.name}`;
  }
}

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => parseRoute(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener("hashchange", onChange);
    onChange();
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
