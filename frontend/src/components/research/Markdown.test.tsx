import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { SafeMarkdown } from "./Markdown";

const MALICIOUS = [
  "# Findings",
  "",
  "<script>window.__pwned = true</script>",
  '<img src="x" onerror="window.__pwned = true">',
  '<div onclick="alert(1)">click me</div>',
  "[a link](javascript:alert(1))",
  '<a href="javascript:alert(2)">raw link</a>',
  "![tracker](https://evil.example/pixel.png)",
  "Safe **bold** text and an [external source](https://example.org/report).",
].join("\n\n");

describe("SafeMarkdown sanitization", () => {
  it("strips scripts, event handlers, javascript: URLs and raw HTML", () => {
    const { container } = render(<SafeMarkdown markdown={MALICIOUS} />);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("[onerror]")).toBeNull();
    expect(container.querySelector("[onclick]")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.innerHTML).not.toMatch(/javascript:/i);
    expect(container.innerHTML).not.toContain("__pwned");
    expect(screen.getByRole("heading", { name: "Findings" })).toBeInTheDocument();
    expect(screen.getByText("bold").tagName).toBe("STRONG");
  });

  it("opens external links safely in a new tab", () => {
    render(<SafeMarkdown markdown="See [the source](https://example.org/report)." />);
    const link = screen.getByRole("link", { name: /the source/ });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("turns only known citation labels into buttons", async () => {
    const onSelect = vi.fn();
    render(
      <SafeMarkdown
        markdown="Employment shifted [1, 2] but not [99]. `code [1]` stays code."
        citations={{ labels: new Set(["1", "2"]), onSelect }}
      />,
    );
    const buttons = screen.getAllByRole("button", { name: /Citation \d/ });
    expect(buttons.map((button) => button.textContent)).toEqual(["1", "2"]);
    expect(screen.getByText(/\[99\]/)).toBeInTheDocument();
    expect(screen.getByText("code [1]").tagName).toBe("CODE");
    await userEvent.click(buttons[1] ?? document.body);
    expect(onSelect).toHaveBeenCalledWith("2");
  });

  it("keeps citation buttons (and their focus) across re-renders with new handlers", async () => {
    const first = vi.fn();
    const second = vi.fn();
    const markdown = "Employment shifted [1].";
    const { rerender } = render(<SafeMarkdown markdown={markdown} citations={{ labels: new Set(["1"]), onSelect: first }} />);
    const button = screen.getByRole("button", { name: "Citation 1: open evidence" });
    button.focus();

    // The parent re-renders (e.g. the URL changed when the evidence drawer opened) with a fresh handlers object.
    rerender(<SafeMarkdown markdown={markdown} citations={{ labels: new Set(["1"]), onSelect: second }} />);
    const after = screen.getByRole("button", { name: "Citation 1: open evidence" });
    expect(after).toBe(button); // same DOM node: not remounted
    expect(after).toHaveFocus();
    await userEvent.click(after);
    expect(second).toHaveBeenCalledWith("1");
    expect(first).not.toHaveBeenCalled();
  });
});
