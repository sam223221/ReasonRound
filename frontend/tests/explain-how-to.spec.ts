import { expect, test } from "@playwright/test";
import { closeOpenSession, login, pointAtLine } from "./fixtures";

test("live coding: the eye beside Explain shows what Explain does, and nothing opens by itself", async ({ browser }) => {
  const teacher = await (await browser.newContext()).newPage();
  const student = await (await browser.newContext()).newPage();
  await login(teacher);
  await closeOpenSession(teacher);
  const view = await (await teacher.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } })).json();
  await teacher.request.post(`/api/teacher/sessions/${view.session.id}/part`, { data: { part: "coding" } });

  await student.goto(`/?code=${view.session.join_code}`);
  await student.getByRole("button", { name: "Join" }).click();
  await expect(student.getByRole("heading", { name: "Live coding" })).toBeVisible();

  const eye = student.getByRole("button", { name: "What Explain does" });
  const card = student.getByText("Highlight code you don't understand and press Explain.");
  await expect(eye).toBeVisible();
  await expect(eye).toHaveAttribute("aria-expanded", "false");
  await expect(card).toHaveCount(0);

  await eye.click();
  await expect(card).toBeVisible();
  await expect(eye).toHaveAttribute("aria-expanded", "true");
  await student.screenshot({ path: "test-results/explain-how-to-closed-code.png" });
  await student.keyboard.press("Escape");
  await expect(card).toHaveCount(0);
  await expect(eye).toBeFocused();

  // While the teacher asks, the eye is there too, and a click outside the card closes it.
  await teacher.goto("/teach");
  await pointAtLine(teacher, 4);
  await teacher.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(student.getByText("0 of 5 lines")).toBeVisible();
  await eye.click();
  await expect(card).toBeVisible();
  await student.waitForTimeout(6000); // the demo's answer step
  await student.screenshot({ path: "test-results/explain-how-to-ask.png" });
  await student.getByRole("heading", { level: 1 }).click();
  await expect(card).toHaveCount(0);
  await closeOpenSession(teacher);
});
