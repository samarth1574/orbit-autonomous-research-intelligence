import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { jsonResponse, sseFrame, sseResponse } from "@/test/fetch";
import { quality, taskDetail } from "@/test/fixtures";
import { createFakeApi, renderApp } from "@/test/render";

const TASK = taskDetail({ id: "task-e", title: "Evidence task", objective: "Objective about heat-pump adoption costs in the UK." });
const EVIDENCE = {
  id: "ev-1",
  evidence_type: "statistic",
  content: "Installation costs fell 18% between 2021 and 2024.",
  locator: null,
  retrieved_at: "2026-11-13T10:00:00Z",
  step_id: null,
  source: {
    id: "src-1",
    kind: "web_page",
    title: "Heat pump cost tracker",
    url: "https://tracker.example.org/heat-pumps",
    publisher: "Fixture Energy Desk",
    published_at: "2025-01-10",
    availability: "available",
  },
};

function workspaceApi() {
  return createFakeApi()
    .on("GET", /^\/api\/research\/task-e$/, () => jsonResponse(TASK))
    .on("GET", /^\/api\/research\/task-e\/stream$/, () => sseResponse(sseFrame({ seq: 4, type: "task.completed", task_id: "task-e" })))
    .on("GET", /^\/api\/research\/task-e\/quality$/, () => jsonResponse(quality))
    .on("GET", /^\/api\/research\/task-e\/evidence$/, () => jsonResponse({ items: [EVIDENCE], next_cursor: null }));
}

describe("Evidence drawer", () => {
  it("opens from the Evidence Explorer and returns focus to the item when it closes", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/research/task-e/evidence", workspaceApi());
    const item = await screen.findByRole("button", { name: /Installation costs fell 18%/ });
    await user.click(item);

    const drawer = await screen.findByRole("dialog", { name: "Evidence" });
    expect(within(drawer).getByRole("heading", { name: "Heat pump cost tracker" })).toBeInTheDocument();
    expect(router.state.location.search).toBe("?evidence=ev-1");

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(router.state.location.search).toBe("");
    expect(item).toHaveFocus();
  });

  it("opened from a deep link, closes without throwing focus away", async () => {
    const user = userEvent.setup();
    renderApp("/research/task-e/evidence?evidence=ev-1", workspaceApi());
    const drawer = await screen.findByRole("dialog", { name: "Evidence" });
    expect(await within(drawer).findByText(EVIDENCE.content)).toBeInTheDocument();
    await user.click(within(drawer).getByRole("button", { name: "Close panel" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });
});
