import { expect, test, type Page } from "@playwright/test";

import { apiTask, createResearch, headerStatus, openAs, requireLiveStack, signalWorker, USERS } from "./helpers";

/** Event sequence numbers shown in the timeline ("#12"); duplicates would mean a replay was merged twice. */
async function timelineSeqs(page: Page): Promise<string[]> {
  const log = page.getByRole("log", { name: "Research timeline" });
  return log.getByText(/^#\d+$/).allTextContents();
}

test.describe("Stale task state", () => {
  requireLiveStack();

  test.afterEach(() => {
    signalWorker("SIGCONT");
  });

  test("reloading during a run shows the current state, then the page catches up live", async ({ page, request }) => {
    await openAs(page, USERS.carol);
    signalWorker("SIGSTOP"); // hold the run in the queue so the page can be reloaded mid-run
    const taskId = await createResearch(page, `Assess AI quality inspection adoption in Indian manufacturing since 2021 (stale${Date.now()}).`, {
      mode: "Quick",
    });
    await expect(headerStatus(page, "Queued")).toBeVisible();

    await page.reload();
    await expect(headerStatus(page, "Queued")).toBeVisible();
    expect((await apiTask(request, taskId, USERS.carol)).status).toBe("queued");
    await page.getByRole("link", { name: "Timeline", exact: true }).click();
    const log = page.getByRole("log", { name: "Research timeline" });
    await expect(log.getByText("Task created")).toBeVisible();
    await expect(log.getByText("Research started")).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Open report" })).toHaveCount(0);

    // Resume: the reloaded page receives the rest of the run over SSE without another reload.
    signalWorker("SIGCONT");
    await expect(log.getByText("Research completed")).toBeVisible({ timeout: 120_000 });
    await expect(headerStatus(page, "Completed")).toBeVisible();
    await expect(page.getByRole("link", { name: "Open report" })).toBeVisible();
    const live = await timelineSeqs(page);
    expect(new Set(live).size).toBe(live.length);

    // A reload after completion shows the same persisted state and the same events, once each.
    const task = await apiTask(request, taskId, USERS.carol);
    expect(task.status).toBe("completed");
    await page.reload();
    await expect(headerStatus(page, "Completed")).toBeVisible();
    await expect(page.getByText(/\d+ persisted events · stream complete/)).toBeVisible();
    const replayed = await timelineSeqs(page);
    expect(new Set(replayed).size).toBe(replayed.length);
    expect(replayed.length).toBe(live.length);
    await expect(page.getByRole("link", { name: /^Evidence \d+$/ })).toHaveText(`Evidence${task.counts.evidence}`);
    await expect(page.getByRole("link", { name: /^Claims \d+$/ })).toHaveText(`Claims${task.counts.claims}`);
  });
});
