import { expect, test, type Page } from "@playwright/test";
import { pointAtLine } from "./fixtures";

const PASSWORD = "browser-test-only"; // LEAGUE_TEACHER_PASSWORD in scripts/test_server.py

async function loginAsTeacher(page: Page) {
  await page.goto("/teach");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Lessons" })).toBeVisible();
}

test("a wrong teacher password is refused with a clear message", async ({ page }) => {
  await page.goto("/teach");
  await page.getByLabel("Password").fill("not-the-password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("alert")).toHaveText("Wrong password.");
});

test("a code nobody has opened is refused", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Code").fill("zzzzzz");
  await page.getByRole("button", { name: "Join" }).click();
  await expect(page.getByRole("alert")).toHaveText("No session with that code.");
});

test("a screen that fails to load says so and offers Reload", async ({ page }) => {
  await page.route("**/pages/teacher/TeacherApp.tsx*", (route) => route.abort());
  await page.goto("/teach");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("alert")).toHaveText(/This part of the page didn't load\./);
  await expect(page.getByRole("button", { name: "Reload" })).toBeVisible();
});

test("a lecture from joining to closing", async ({ browser }) => {
  const teacherContext = await browser.newContext();
  const studentContext = await browser.newContext();
  const teacher = await teacherContext.newPage();
  const student = await studentContext.newPage();

  // Teacher: log in and start the built-in lesson.
  await loginAsTeacher(teacher);
  await teacher
    .getByRole("row", { name: /Interfaces and polymorphism/ })
    .getByRole("button", { name: "Start session" })
    .click();
  const code = (await teacher.locator(".join-chip").innerText()).trim();
  expect(code).toMatch(/^[A-Z0-9]{6}$/);

  // Student: join with the code (typed sloppily, as in the room) and get a random name.
  await student.goto("/");
  await student.getByLabel("Code").fill(` ${code.toLowerCase().slice(0, 3)} ${code.slice(3)} `);
  await student.getByRole("button", { name: "Join" }).click();
  const name = (await student.locator(".topbar-name").innerText()).trim();
  expect(name).toMatch(/^[A-Z][a-z]+ [A-Z][a-z]+/);
  await expect(student.getByRole("heading", { name })).toBeVisible();
  await expect(teacher.getByRole("list").getByText(name)).toBeVisible();

  // Live coding: the teacher asks after line 6, the student types the line into the gap.
  await teacher.getByRole("button", { name: "Start live coding" }).click();
  await expect(teacher.getByRole("radio", { name: "Live coding" })).toBeChecked();
  await teacher.getByLabel("Question (optional)").fill("What do we print at the end?");
  await pointAtLine(teacher, 6);
  await teacher.getByRole("button", { name: "Ask" }).click();
  await expect(teacher.getByRole("button", { name: "Stop answers" })).toBeVisible();

  await expect(student.getByRole("heading", { name: "What do we print at the end?" })).toBeVisible();
  await student.locator(".cm-line.cm-gap").click(); // the one editable line; the rest of the code is read-only
  await student.keyboard.type('Console.WriteLine("Done");');
  await student.getByRole("button", { name: "Send" }).click();
  await expect(student.getByRole("status").filter({ hasText: "Sent" })).toBeVisible();
  await expect(teacher.getByRole("region", { name: "Answers" })).toContainText('Console.WriteLine("Done");');
  await teacher.getByRole("button", { name: "Stop answers" }).click();
  await expect(teacher.getByRole("button", { name: "Stop answers" })).toHaveCount(0);

  // Exercises: the student answers an open task and moves on.
  await teacher.getByRole("radio", { name: "Exercises" }).click();
  await expect(student.getByText(/^Task \d+ of 10$/)).toBeVisible();
  const state = await (await student.request.get("/api/state")).json();
  const items: { position: number; type: string }[] = state.tasks.items;
  expect(items).toHaveLength(10);
  const at = items.findIndex((i) => i.type === "open");
  expect(at).toBeGreaterThanOrEqual(0);
  await student.getByRole("button", { name: `Task ${at + 1}`, exact: true }).click();
  await expect(student.getByText(`Task ${at + 1} of 10`)).toBeVisible();
  await student.getByLabel("Your answer").fill("The loop only needs the interface, so any shape works there.");
  await Promise.all([
    student.waitForResponse((r) => r.url().includes("/answer") && r.ok()),
    student.getByRole("button", { name: "Send" }).click(),
  ]);
  await expect(student.getByRole("button", { name: `Task ${at + 1}, done`, exact: true })).toBeVisible();

  const forward = at < items.length - 1;
  const moveTo = forward ? at + 1 : at - 1;
  await student.getByRole("button", { name: forward ? "Next" : "Back", exact: true }).click();
  await expect(student.getByText(`Task ${moveTo + 1} of 10`)).toBeVisible();

  // The teacher's tile follows the student: it names the question they are on, and how many are done.
  const view = await (await student.request.get(`/api/tasks/${items[moveTo].position}`)).json();
  const tile = teacher.getByRole("button", { name: new RegExp(name) });
  await expect(tile).toContainText(view.title);
  await expect(tile).toContainText("1/10 done");

  // Survey: the student answers every question and sends it.
  await teacher.getByRole("radio", { name: "Survey" }).click();
  await expect(student.getByRole("heading", { name: "Survey" })).toBeVisible();
  for (const scale of await student.locator("fieldset.scale").all()) await scale.locator("label.scale-point", { hasText: "4" }).click();
  for (const choices of await student.locator("fieldset.choices").all()) await choices.locator("label.option").first().click();
  await student.getByRole("button", { name: "Send" }).click();
  await expect(student.getByRole("heading", { name: "Thanks. You can close this tab." })).toBeVisible();
  await expect(teacher.getByText("of 1 sent")).toBeVisible();
  await expect(teacher.locator(".count-big")).toHaveText("1");

  // Close: the teacher confirms, the student is told it is over and the code stops working.
  await teacher.getByRole("button", { name: "Close session" }).click();
  await teacher.getByRole("dialog").getByRole("button", { name: "Close session" }).click();
  await expect(teacher).toHaveURL(/\/teach\/sessions\/\d+$/);
  await expect(teacher.getByRole("heading", { name: "Interfaces and polymorphism" })).toBeVisible();
  await expect(student.getByText("This session has ended.").first()).toBeVisible();
  await student.reload();
  await student.getByLabel("Code").fill(code);
  await student.getByRole("button", { name: "Join" }).click();
  await expect(student.getByRole("alert")).toHaveText("No session with that code.");

  await teacherContext.close();
  await studentContext.close();
});
