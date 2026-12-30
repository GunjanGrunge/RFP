import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  it.each([
    ["draft", "Draft"],
    ["in_review", "In review"],
    ["final", "Approved"],
  ] as const)("labels %s as %s", (status, label) => {
    render(<StatusBadge status={status} />);
    const el = screen.getByText(label);
    expect(el).toHaveClass("badge", `status-${status}`);
  });

  it("does not crash on an unknown status and shows plain text", () => {
    render(<StatusBadge status={"weird" as never} />);
    expect(screen.getByText("weird")).toBeInTheDocument();
  });

  it("does not crash on a missing status", () => {
    render(<StatusBadge status={undefined as never} />);
    expect(screen.getByText("Unknown")).toBeInTheDocument();
  });
});
