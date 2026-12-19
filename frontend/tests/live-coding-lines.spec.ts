import { expect, test } from "@playwright/test";
import { closeOpenSession, login, pointAtLine } from "./fixtures";

test("live coding: the teacher sets how many lines students write, and gives more while asking", async ({ browser }) => {
  const teacher = await (await browser.newContext()).newPage();
  const student = await (await browser.newContext()).newPage();
  await login(teacher);
  await closeOpenSession(teacher);
  const view = await (await teacher.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } })).json();
  await teacher.request.post(`/api/teacher/sessions/${view.session.id}/part`, { data: { part: "coding" } });

  await student.goto(`/?code=${view.session.join_code}`);
  await student.getByRole("button", { name: "Join" }).click();
  await expect(student.getByRole("heading", { name: "Live coding" })).toBeVisible();

  // 5 lines unless the teacher changes it; here, 3.
  await teacher.goto("/teach");
  const form = teacher.getByRole("form", { name: "Ask the class" });
  const lines = form.getByRole("group", { name: "Lines students can write" });
  await expect(lines.getByRole("status")).toHaveText("5");
  await lines.getByRole("button", { name: "Fewer lines" }).click();
  await lines.getByRole("button", { name: "Fewer lines" }).click();
  await expect(lines.getByRole("status")).toHaveText("3");
  await pointAtLine(teacher, 4);
  await teacher.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(teacher.getByRole("button", { name: "Stop answers" })).toBeVisible();

  // The student fills the three lines; Enter makes no fourth.
  await expect(student.getByText("0 of 3 lines")).toBeVisible();
  await student.locator(".cm-line.cm-gap").click(); // the one editable line; the rest of the code is read-only
  await student.keyboard.type("int a = 1;\nint b = 2;\nint c = 3;");
  await student.keyboard.press("Enter");
  await expect(student.getByText("3 of 3 lines")).toBeVisible();
  await expect(student.locator(".cm-line.cm-gap")).toHaveCount(3);

  // The teacher gives two more without stopping the question; the student's lines stay and the fourth goes in.
  const live = teacher.getByRole("region", { name: "Write the next line" });
  const more = live.getByRole("group", { name: "Lines students can write" });
  await expect(more.getByRole("status")).toHaveText("3");
  await more.getByRole("button", { name: "More lines" }).click();
  await more.getByRole("button", { name: "More lines" }).click();
  await expect(more.getByRole("status")).toHaveText("5");
  await expect(student.getByText("3 of 5 lines")).toBeVisible();
  await student.locator(".cm-line.cm-gap").last().click();
  await student.keyboard.press("End");
  await student.keyboard.type("\nint d = 4;");
  await expect(student.getByText("4 of 5 lines")).toBeVisible();
  await expect(student.locator(".cm-line.cm-gap")).toHaveCount(4);
  await student.getByRole("button", { name: "Send" }).click();
  await expect(student.getByRole("status").filter({ hasText: "Sent" })).toBeVisible();
  await expect(teacher.getByRole("button", { name: "Stop answers" })).toBeVisible();
  await closeOpenSession(teacher);
});
