export type StepItem = { id: string; label: string; number?: number; state: "done" | "current" | "available" | "upcoming" };

export function Stepper({
  steps,
  onStepClick,
}: {
  steps: StepItem[];
  onStepClick?: (id: string) => void;
}) {
  const list = Array.isArray(steps) ? steps : [];
  return (
    <ol className="stepper">
      {list.map((step, index) => {
        const marker = (
          <span className="step-marker" aria-hidden="true">
            {step.state === "done" ? "✓" : step.number ?? index + 1}
          </span>
        );
        const key = `${step.id}-${index}`;
        if (step.state === "done" || step.state === "available") {
          return (
            <li key={key} className={`step step-${step.state}`}>
              <button type="button" className="step-button" onClick={() => onStepClick?.(step.id)}>
                {marker}
                <span className="step-label">{step.label}</span>
                {step.state === "done" && <span className="visually-hidden"> (completed)</span>}
              </button>
            </li>
          );
        }
        if (step.state === "current") {
          return (
            <li key={key} className="step step-current">
              <span className="step-button" aria-current="step">
                {marker}
                <span className="step-label">{step.label}</span>
                <span className="visually-hidden"> (current step)</span>
              </span>
            </li>
          );
        }
        return (
          <li key={key} className="step step-upcoming">
            <span className="step-button">
              {marker}
              <span className="step-label">{step.label}</span>
              <span className="visually-hidden"> (not started)</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
