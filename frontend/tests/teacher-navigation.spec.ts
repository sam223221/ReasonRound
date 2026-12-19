import { expect, test, type Locator, type Page } from "@playwright/test";
import { closeOpenSession, login } from "./fixtures";

const crumbs = (page: Page) => page.getByRole("navigation", { name: "Breadcrumb" });

/** Left and right gaps between `el` and the window's edges. */
const gaps = (el: Locator) =>
  el.evaluate((e) => {
    const r = e.getBoundingClientRect();
    return { left: Math.round(r.left), right: Math.round(window.innerWidth - r.right) };
  });

test("the lesson editor and the summary lead back to Lessons, and the editor sits in the middle", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await login(page);
  await closeOpenSession(page);

  // The editor: a trail back to the lessons, the lesson's name as where you are.
  await page.goto("/teach/lessons/builtin-interfaces");
  const trail = crumbs(page);
  await expect(trail.getByRole("link", { name: "Lessons" })).toBeVisible();
  await expect(trail.locator('[aria-current="page"]')).toHaveText("Interfaces and polymorphism");

  // Centred: the same gap on both sides, and the same edges as the top bar's contents.
  const editor = page.locator(".ls-editor");
  const editorGaps = await gaps(editor);
  expect(Math.abs(editorGaps.left - editorGaps.right)).toBeLessThanOrEqual(1);
  const barGaps = await gaps(page.locator(".topbar-start"));
  expect(Math.abs(editorGaps.left - barGaps.left)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: "/tmp/aita-nav/editor.png" });

  await trail.getByRole("link", { name: "Lessons" }).click();
  await expect(page).toHaveURL(/\/teach\/lessons$/);
  await expect(page.getByRole("heading", { name: "Lessons", level: 1 })).toBeVisible();

  // A new lesson with an edit not saved: the trail still asks before leaving, like every other way out.
  await page.goto("/teach/lessons/new?from=builtin-interfaces");
  await expect(crumbs(page).locator('[aria-current="page"]')).toHaveText("Interfaces and polymorphism (copy)");
  await page.getByLabel("Title").fill("Trees, part 2");
  await expect(crumbs(page).locator('[aria-current="page"]')).toHaveText("Trees, part 2");
  await crumbs(page).getByRole("link", { name: "Lessons" }).click();
  const dialog = page.getByRole("dialog", { name: "Leave without saving?" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Keep editing" }).click();
  await expect(page).toHaveURL(/\/teach\/lessons\/new/);
  await crumbs(page).getByRole("link", { name: "Lessons" }).click();
  await dialog.getByRole("button", { name: "Leave" }).click();
  await expect(page).toHaveURL(/\/teach\/lessons$/);

  // A closed session's summary: the trail goes back to the lessons, where its session is listed.
  const { session } = await (await page.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } })).json();
  await page.request.post(`/api/teacher/sessions/${session.id}/close`);
  await page.goto(`/teach/sessions/${session.id}`);
  await expect(crumbs(page).locator('[aria-current="page"]')).toHaveText("Summary");
  await page.screenshot({ path: "/tmp/aita-nav/summary.png" });
  await crumbs(page).getByRole("link", { name: "Lessons" }).click();
  await expect(page).toHaveURL(/\/teach\/lessons$/);
});
