import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ModelUsage } from "./panels";

function value(label: string): string | null {
  const row = screen.getByText(label).closest("div");
  if (!row) throw new Error(`no row for ${label}`);
  return within(row).getByRole("definition").textContent;
}

describe("ModelUsage", () => {
  it("is hidden for deterministic runs, which make no model calls", () => {
    const { container } = render(<ModelUsage usage={{ input_tokens: 0 }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows tokens, model time per call and the estimated cost of a live run", () => {
    render(
      <ModelUsage
        usage={{ model_calls: 4, input_tokens: 12000, output_tokens: 3400, model_latency_ms: 9800, model_cost_micro_usd: 82000 }}
      />,
    );
    expect(screen.getByLabelText("Model usage")).toBeInTheDocument();
    expect(value("Model calls")).toBe("4");
    expect(value("Tokens in / out")).toMatch(/^12,000 \/ 3,400$/);
    expect(value("Model time")).toBe("9.8 s (2,450 ms per call)");
    expect(value("Estimated cost")).toBe("$0.0820");
  });

  it("never shows a made-up cost for a model without a known price", () => {
    render(<ModelUsage usage={{ model_calls: 2, input_tokens: 10, output_tokens: 5, model_unpriced_calls: 1 }} />);
    expect(value("Estimated cost")).toBe("unpriced model");
    expect(value("Model time")).toBe("—");
  });
});
