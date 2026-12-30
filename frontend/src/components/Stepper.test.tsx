import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Stepper, type StepItem } from "./Stepper";

function steps(): StepItem[] {
  return [
    { id: "upload", label: "Upload requirements", state: "done" },
    { id: "summary", label: "Review summary", state: "done" },
    { id: "template", label: "Select template", state: "current" },
    { id: "draft", label: "Draft & refine", state: "upcoming" },
    { id: "approve", label: "Approve & export", state: "upcoming" },
  ];
}

describe("Stepper", () => {
  it("renders an ordered list of all steps with numbers", () => {
    render(<Stepper steps={steps()} />);
    expect(screen.getByRole("list")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByText("Upload requirements")).toBeInTheDocument();
  });

  it("marks only the current step with aria-current=step", () => {
    render(<Stepper steps={steps()} />);
    const current = document.querySelectorAll('[aria-current="step"]');
    expect(current).toHaveLength(1);
    expect(current[0]).toHaveTextContent("Select template");
  });

  it("makes done steps buttons and current/upcoming steps not", () => {
    render(<Stepper steps={steps()} />);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([
      expect.stringContaining("Upload requirements"),
      expect.stringContaining("Review summary"),
    ]);
    expect(screen.queryByRole("button", { name: /Select template/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Draft & refine/ })).toBeNull();
  });

  it("announces state to screen readers", () => {
    render(<Stepper steps={steps()} />);
    expect(screen.getByRole("button", { name: /Upload requirements.*completed/i })).toBeInTheDocument();
    expect(screen.getByText(/Draft & refine/).closest("li")).toHaveTextContent(/not started/i);
  });

  it("calls onStepClick with the id when a done step is clicked", async () => {
    const onStepClick = vi.fn();
    render(<Stepper steps={steps()} onStepClick={onStepClick} />);
    await userEvent.click(screen.getByRole("button", { name: /Review summary/ }));
    expect(onStepClick).toHaveBeenCalledWith("summary");
    expect(onStepClick).toHaveBeenCalledTimes(1);
  });

  it("does not call onStepClick for current or upcoming steps", async () => {
    const onStepClick = vi.fn();
    render(<Stepper steps={steps()} onStepClick={onStepClick} />);
    await userEvent.click(screen.getByText("Select template"));
    await userEvent.click(screen.getByText("Draft & refine"));
    expect(onStepClick).not.toHaveBeenCalled();
  });

  it("is keyboard operable with Tab then Enter and Space", async () => {
    const onStepClick = vi.fn();
    render(<Stepper steps={steps()} onStepClick={onStepClick} />);
    await userEvent.tab();
    expect(screen.getByRole("button", { name: /Upload requirements/ })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(onStepClick).toHaveBeenLastCalledWith("upload");
    await userEvent.tab();
    await userEvent.keyboard(" ");
    expect(onStepClick).toHaveBeenLastCalledWith("summary");
    await userEvent.tab();
    expect(document.body).toHaveFocus();
  });

  it("does not crash without onStepClick and with no steps", async () => {
    const { rerender } = render(<Stepper steps={steps()} />);
    await userEvent.click(screen.getByRole("button", { name: /Upload requirements/ }));
    rerender(<Stepper steps={[]} />);
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    rerender(<Stepper steps={undefined as never} />);
  });
});
