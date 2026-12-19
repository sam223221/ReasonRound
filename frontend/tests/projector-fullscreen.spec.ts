import { expect, test } from "@playwright/test";
import { closeOpenSession, login } from "./fixtures";

test("the projector goes full screen from the button at the top right, and back", async ({ page }) => {
  await login(page);
  await closeOpenSession(page);
  await page.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } });

  await page.goto("/projector");
  const button = page.getByRole("button", { name: "Full screen" });
  await expect(button).toBeVisible();

  // Top right corner of the screen.
  const box = (await button.boundingBox())!;
  const viewport = page.viewportSize()!;
  expect(box.x + box.width).toBeGreaterThan(viewport.width - 40);
  expect(box.y).toBeLessThan(40);

  // It fades while the mouse rests, and comes back when it moves.
  await expect(button).toHaveCSS("opacity", "0", { timeout: 5000 });
  await page.mouse.move(200, 200);
  await page.mouse.move(220, 220);
  await expect(button).toHaveCSS("opacity", "1");

  await button.click();
  await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
  const exit = page.getByRole("button", { name: "Exit full screen" });
  await expect(exit).toBeVisible();

  await exit.click();
  await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(false);
  await expect(page.getByRole("button", { name: "Full screen" })).toBeVisible();

  // F does the same.
  await page.keyboard.press("f");
  await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(true);
  await page.keyboard.press("f");
  await expect.poll(() => page.evaluate(() => document.fullscreenElement !== null)).toBe(false);

  // The copy in the teacher's drawing modal has none.
  await page.goto("/projector?mirror=1");
  await expect(page.locator(".proj")).toBeVisible();
  await expect(page.locator(".proj-fullscreen")).toHaveCount(0);
});
