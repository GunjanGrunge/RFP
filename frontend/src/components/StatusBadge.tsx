import type { RfpStatus } from "../api/types";

const LABELS: Record<RfpStatus, string> = {
  draft: "Draft",
  in_review: "In review",
  final: "Approved",
};

export function StatusBadge({ status }: { status: RfpStatus }) {
  const known = typeof status === "string" && Object.prototype.hasOwnProperty.call(LABELS, status);
  const label = known ? LABELS[status] : typeof status === "string" && status ? status : "Unknown";
  const cls = known ? `status-${status}` : "status-unknown";
  return <span className={`badge status-badge ${cls}`}>{label}</span>;
}
