import { expect, test } from "@playwright/test";
import { closeOpenSession, login, pointAtLine } from "./fixtures";

test("live coding: ask at the cursor's line without a question, and see what the class asks to have explained", async ({ browser }) => {
  const teacher = await (await browser.newContext()).newPage();
  const student = await (await browser.newContext()).newPage();
  await login(teacher);
  await closeOpenSession(teacher);
  const view = await (await teacher.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } })).json();
  await teacher.request.post(`/api/teacher/sessions/${view.session.id}/part`, { data: { part: "coding" } });

  await student.goto(`/?code=${view.session.join_code}`);
  await student.getByRole("button", { name: "Join" }).click();
  await expect(student.getByRole("heading", { name: "Live coding" })).toBeVisible();

  await teacher.goto("/teach");
  const asked = teacher.getByRole("region", { name: "Asked to explain" });
  await expect(asked.getByText("Nobody has asked yet.")).toBeVisible();
  // A student highlights `foreach` and asks: the teacher sees it, where it is, and how many asked, without a reload.
  expect((await student.request.post("/api/explain", { data: { context: "coding", selection: "foreach", level: "simple" } })).ok()).toBeTruthy();
  await expect(asked.getByRole("listitem")).toHaveCount(1);
  await expect(asked.getByRole("listitem")).toContainText("foreach");
  await expect(asked.getByRole("listitem")).toContainText("Line 3");

  // No line to type: the answers go after the line the cursor is on. No question either.
  await expect(teacher.getByText("Answers go after line —")).toBeVisible();
  await pointAtLine(teacher, 4);
  await teacher.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(teacher.getByRole("button", { name: "Stop answers" })).toBeVisible();
  await expect(teacher.getByRole("heading", { name: "Write the next line" })).toBeVisible();
  await expect(teacher.getByText("After line 4")).toBeVisible();
  await expect(student.getByRole("heading", { name: "Write the next line" })).toBeVisible();
  await closeOpenSession(teacher);
});
