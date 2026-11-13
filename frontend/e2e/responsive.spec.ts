import { expect, test, type Locator, type Page } from "@playwright/test";
import { z } from "zod";

import {
  apiCreateTask,
  apiGet,
  expectNoHorizontalOverflow,
  FIXTURE_OBJECTIVE,
  openAs,
  requireLiveStack,
  USERS,
  waitForTerminal,
} from "./helpers";

/**
 * Responsive and accessibility pass at desktop (1440), tablet (768) and mobile
 * (375): no horizontal page overflow on any route, drawers and dialogs fully on
 * screen, visible focus, focus trapped in dialogs and returned on close, and the
 * loading / empty states.
 */
const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "mobile", width: 375, height: 812 },
] as const;

const STATIC_ROUTES = ["/", "/research/new", "/history", "/sources", "/analytics", "/trust", "/settings", "/no-such-page"];
const TASK_TABS = ["", "/timeline", "/plan", "/evidence", "/claims", "/conflicts", "/gaps", "/intelligence", "/provenance", "/report"];

let taskId = "";
let claimId = "";

test.beforeAll(async ({ request }) => {
  if (!process.env.E2E_BASE_URL || !process.env.E2E_API_URL) return;
  taskId = await apiCreateTask(request, USERS.carol, `${FIXTURE_OBJECTIVE} (layout${Date.now()})`, "standard");
  expect(await waitForTerminal(request, taskId, USERS.carol)).toBe("completed");
  const claims = z
    .object({ items: z.array(z.object({ id: z.string() })) })
    .parse(await apiGet(request, `/api/research/${taskId}/claims?limit=1`, USERS.carol));
  claimId = claims.items[0]?.id ?? "";
});

async function expectOnScreen(page: Page, locator: Locator, what: string): Promise<void> {
  const box = await locator.boundingBox();
  expect(box, `${what} has a box`).not.toBeNull();
  const viewport = page.viewportSize();
  if (!box || !viewport) return;
  expect(box.x, `${what} left edge`).toBeGreaterThanOrEqual(0);
  expect(box.y, `${what} top edge`).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width, `${what} right edge`).toBeLessThanOrEqual(viewport.width + 0.5);
  expect(box.y + box.height, `${what} bottom edge`).toBeLessThanOrEqual(viewport.height + 0.5);
}

/** The focused element shows a focus indicator (ring via box-shadow, or an outline). */
async function expectVisibleFocus(page: Page, what: string): Promise<void> {
  const style = await page.evaluate(() => {
    const element = document.activeElement;
    if (!element || element === document.body) return null;
    const computed = getComputedStyle(element);
    return { boxShadow: computed.boxShadow, outline: computed.outlineStyle, outlineWidth: computed.outlineWidth };
  });
  expect(style, `${what}: something has focus`).not.toBeNull();
  const visible = !!style && (style.boxShadow !== "none" || (style.outline !== "none" && style.outlineWidth !== "0px"));
  expect(visible, `${what}: focus indicator ${JSON.stringify(style)}`).toBe(true);
}

/** Tabs through a dialog in both directions; focus must never leave it. */
async function expectFocusTrapped(page: Page, dialog: Locator, what: string): Promise<void> {
  for (const key of ["Tab", "Shift+Tab"]) {
    for (let index = 0; index < 12; index += 1) {
      await page.keyboard.press(key);
      const inside = await dialog.evaluate((element) => element.contains(document.activeElement));
      expect(inside, `${what}: focus stays in the dialog after ${String(index + 1)} × ${key}`).toBe(true);
    }
  }
}

for (const viewport of VIEWPORTS) {
  test.describe(`Responsive · ${viewport.name} ${String(viewport.width)}px`, () => {
    requireLiveStack();
    test.use({ viewport: { width: viewport.width, height: viewport.height } });

    test("no horizontal overflow on any route", async ({ page }) => {
      await openAs(page, USERS.carol);
      for (const route of STATIC_ROUTES) {
        await page.goto(route);
        await expect(page.getByRole("main")).toBeVisible();
        await page.waitForLoadState("networkidle");
        await expectNoHorizontalOverflow(page, route);
      }
      for (const tab of [...TASK_TABS, `/claims/${claimId}`]) {
        const route = `/research/${taskId}${tab}`;
        await page.goto(route);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        await page.waitForLoadState("networkidle");
        await expectNoHorizontalOverflow(page, route);
      }
      // Provenance trail fully expanded (its columns scroll inside their own container).
      await page.goto(`/research/${taskId}/provenance`);
      await page.getByRole("region", { name: "Report sections" }).getByRole("button").first().click();
      await page.getByRole("region", { name: "Linked to report section" }).getByRole("button").first().click();
      await expectNoHorizontalOverflow(page, "provenance with a trail");
      // Sign-in page (signed out).
      await page.getByRole("button", { name: "Account menu" }).click();
      await page.getByRole("menuitem", { name: "Sign out" }).click();
      await expect(page.getByRole("heading", { name: "Sign in to ORBIT" })).toBeVisible();
      await expectNoHorizontalOverflow(page, "/sign-in");
    });

    test("drawers and dialogs stay on screen, trap focus and return it", async ({ page }) => {
      await openAs(page, USERS.carol, `/research/${taskId}/report`);
      const citation = page.getByRole("main").getByRole("button", { name: /^Citation \d+: open evidence$/ }).first();
      await citation.focus();
      await page.keyboard.press("Enter");
      const drawer = page.getByRole("dialog", { name: /^Citation \d+$/ });
      await expect(drawer).toBeVisible();
      await expect(drawer.getByRole("heading", { level: 3 }).first()).toBeVisible();
      await page.waitForTimeout(400); // slide-in animation
      await expectOnScreen(page, drawer, "citation drawer");
      await expectFocusTrapped(page, drawer, "citation drawer");
      await expectVisibleFocus(page, "citation drawer");
      await page.keyboard.press("Escape");
      await expect(drawer).toBeHidden();
      await expect(citation).toBeFocused();

      if (viewport.width < 1024) {
        const opener = page.getByRole("button", { name: "Open navigation" });
        await opener.click();
        const nav = page.getByRole("dialog", { name: "Navigation" });
        await expect(nav).toBeVisible();
        await page.waitForTimeout(400);
        await expectOnScreen(page, nav, "navigation drawer");
        await expectFocusTrapped(page, nav, "navigation drawer");
        await page.keyboard.press("Escape");
        await expect(nav).toBeHidden();
        await expect(opener).toBeFocused();
      } else {
        await expect(page.getByRole("complementary", { name: "Sidebar" })).toBeVisible();
      }

      // A centred confirmation dialog (document delete) at this width.
      await page.goto("/sources");
      const remove = page.getByRole("button", { name: /^Delete / }).first();
      if ((await remove.count()) > 0) {
        await remove.click();
        const dialog = page.getByRole("dialog", { name: /^Delete “/ });
        await expect(dialog).toBeVisible();
        await page.waitForTimeout(300);
        await expectOnScreen(page, dialog, "delete dialog");
        await expectFocusTrapped(page, dialog, "delete dialog");
        await page.keyboard.press("Escape");
        await expect(dialog).toBeHidden();
      }
    });

    test("opening a task tab keeps the page at the top and the active tab in view", async ({ page }) => {
      await openAs(page, USERS.carol);
      for (const tab of ["", "/report"]) {
        await page.goto(`/research/${taskId}${tab}`);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        await page.waitForLoadState("networkidle");
        expect(await page.evaluate(() => window.scrollY), `page scroll after opening ${tab || "overview"}`).toBe(0);
        const strip = page.getByRole("navigation", { name: "Research workspace" });
        const active = strip.locator('[aria-current="page"]');
        const [stripBox, tabBox] = await Promise.all([strip.boundingBox(), active.boundingBox()]);
        expect(stripBox && tabBox, "tab strip and active tab are laid out").toBeTruthy();
        if (stripBox && tabBox) {
          expect(tabBox.x).toBeGreaterThanOrEqual(stripBox.x - 0.5);
          expect(tabBox.x + tabBox.width).toBeLessThanOrEqual(stripBox.x + stripBox.width + 0.5);
        }
      }
    });

    test("keyboard focus is visible on navigation and form controls", async ({ page }) => {
      await openAs(page, USERS.carol, "/research/new");
      await page.keyboard.press("Tab"); // skip link
      await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
      await expectVisibleFocus(page, "skip link");
      for (let index = 0; index < 4; index += 1) {
        await page.keyboard.press("Tab");
        await expectVisibleFocus(page, `tab stop ${String(index + 2)}`);
      }
      await page.getByLabel("Research objective").focus();
      await page.keyboard.press("Tab");
      await expectVisibleFocus(page, "after the objective field");
    });

    test("loading and empty states", async ({ page }) => {
      // Empty: dev-bob never creates research in this suite.
      await openAs(page, USERS.bob, "/history");
      await expect(page.getByRole("heading", { name: "Research history", level: 1 })).toBeVisible();
      await expect(page.getByRole("main").getByText("No research yet", { exact: true })).toBeVisible();
      await expectNoHorizontalOverflow(page, "empty history");

      // Loading: hold the task request; the workspace shows an announced skeleton, then the task.
      await openAs(page, USERS.carol);
      let release: () => void = () => undefined;
      const held = new Promise<void>((resolve) => {
        release = resolve;
      });
      await page.route(`**/api/research/${taskId}`, async (route) => {
        await held;
        await route.continue();
      });
      await page.goto(`/research/${taskId}`);
      await expect(page.getByRole("status").filter({ hasText: "Loading research task…" })).toBeAttached();
      await expectNoHorizontalOverflow(page, "loading workspace");
      release();
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    });
  });
}
