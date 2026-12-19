import { expect, test } from "@playwright/test";
import { pointAtLine } from "./fixtures";

test("prepared examples preserve live edits and the session join code", async ({ page }) => {
  await page.goto("/teach");
  await page.getByLabel("Password").fill("browser-test-only");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("link", { name: "Lessons", exact: true })).toBeVisible();
  const lessons = await (await page.request.get("/api/teacher/lessons")).json();
  const lesson = await (await page.request.get(`/api/teacher/lessons/${lessons[0].id}`)).json();
  const first = 'Console.WriteLine("First");';
  const second = 'Console.WriteLine("Second");';
  lesson.title = "Prepared examples browser test";
  lesson.coding = { code: first, examples: [{ id: "first", title: "First example", code: first }, { id: "second", title: "Second example", code: second }] };
  delete lesson.id;
  delete lesson.builtin;
  const saved = await page.request.post("/api/teacher/lessons", { data: lesson });
  expect(saved.ok()).toBeTruthy();
  const savedLesson = await saved.json();
  const started = await page.request.post("/api/teacher/sessions", { data: { lesson_id: savedLesson.id } });
  const session = await started.json();
  await page.goto("/teach");
  await page.getByRole("button", { name: "Start live coding" }).click();
  const joinCode = await page.locator(".join-chip").innerText();
  const editor = page.getByRole("textbox", { name: "Live code", exact: true });
  await editor.fill('Console.WriteLine("Edited first");');
  await page.getByLabel("Prepared example").selectOption("second");
  await expect(editor).toHaveText(second);
  await page.getByLabel("Prepared example").selectOption("first");
  await expect(editor).toHaveText('Console.WriteLine("Edited first");');
  await expect(page.locator(".join-chip")).toHaveText(joinCode);
  await expect(page).toHaveURL(/\/teach$/);
  expect((await (await page.request.get("/api/teacher/sessions/current")).json()).session.id).toBe(session.session.id);
  await page.getByLabel("Question (optional)").fill("What next?");
  await pointAtLine(page, 1);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("button", { name: "Stop answers" })).toBeVisible();
  await page.getByLabel("Prepared example").selectOption("second");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByLabel("Prepared example")).toHaveValue("first");
  await page.getByLabel("Prepared example").selectOption("second");
  await page.getByRole("dialog").getByRole("button", { name: "Close answers and switch" }).click();
  await expect(editor).toHaveText(second);
  await expect(page.getByRole("button", { name: "Stop answers" })).toHaveCount(0);
});

test("students follow the teacher's example; a failed switch keeps the example and offers retry", async ({ browser }) => {
  const teacher = await (await browser.newContext()).newPage();
  const student = await (await browser.newContext()).newPage();
  await teacher.goto("/teach");
  await teacher.getByLabel("Password").fill("browser-test-only");
  await teacher.getByRole("button", { name: "Log in" }).click();
  await expect(teacher.getByRole("link", { name: "Lessons", exact: true })).toBeVisible();
  const open = await (await teacher.request.get("/api/teacher/sessions/current")).json();
  if (open.session) await teacher.request.post(`/api/teacher/sessions/${open.session.id}/close`);
  const lessons = await (await teacher.request.get("/api/teacher/lessons")).json();
  const lesson = await (await teacher.request.get(`/api/teacher/lessons/${lessons[0].id}`)).json();
  const first = 'Console.WriteLine("Alpha");';
  const second = 'Console.WriteLine("Beta");';
  lesson.title = "Students follow examples";
  lesson.coding = { code: first, examples: [{ id: "alpha", title: "Alpha", code: first }, { id: "beta", title: "Beta", code: second }] };
  delete lesson.id;
  delete lesson.builtin;
  const savedLesson = await (await teacher.request.post("/api/teacher/lessons", { data: lesson })).json();
  await teacher.request.post("/api/teacher/sessions", { data: { lesson_id: savedLesson.id } });
  await teacher.goto("/teach");
  const code = (await teacher.locator(".join-chip").innerText()).trim();

  await student.goto("/");
  await student.getByLabel("Code").fill(code);
  await student.getByRole("button", { name: "Join" }).click();
  await teacher.getByRole("button", { name: "Start live coding" }).click();
  await expect(student.getByText(first)).toBeVisible();

  await teacher.getByLabel("Question (optional)").fill("Which line comes next?");
  await pointAtLine(teacher, 1);
  await teacher.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(student.getByRole("heading", { name: "Which line comes next?" })).toBeVisible();
  const asked = (await (await student.request.get("/api/state")).json()).coding.ask.no;

  // The first try fails: the example on screen stays, with a way to try again inside the dialog.
  let failures = 1;
  await teacher.route("**/coding/example", (route) => (failures-- > 0 ? route.fulfill({ status: 500, body: "{}" }) : route.continue()));
  await teacher.getByLabel("Prepared example").selectOption("beta");
  await teacher.getByRole("dialog").getByRole("button", { name: "Close answers and switch" }).click();
  await expect(teacher.getByRole("dialog").getByRole("alert")).toBeVisible();
  await expect(teacher.getByRole("textbox", { name: "Live code", exact: true })).toHaveText(first);
  await teacher.getByRole("dialog").getByRole("button", { name: "Close answers and switch" }).click();
  await expect(teacher.getByRole("textbox", { name: "Live code", exact: true })).toHaveText(second);

  // The student follows, and a line written for the closed ask doesn't land in the new example.
  await expect(student.getByText(second)).toBeVisible();
  await expect(student.getByRole("heading", { name: "Which line comes next?" })).toHaveCount(0);
  const late = await student.request.post("/api/coding/answer", { data: { code: "Console.WriteLine(1);", ask_no: asked } });
  expect(late.ok()).toBeFalsy();
  await expect(teacher.getByLabel("Prepared example")).toHaveValue("beta");
});

test("a poll that started before a switch can't put the old example back", async ({ page }) => {
  await page.goto("/teach");
  await page.getByLabel("Password").fill("browser-test-only");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("link", { name: "Lessons", exact: true })).toBeVisible();
  const lessons = await (await page.request.get("/api/teacher/lessons")).json();
  const lesson = await (await page.request.get(`/api/teacher/lessons/${lessons[0].id}`)).json();
  const first = 'Console.WriteLine("Old");';
  const second = 'Console.WriteLine("New");';
  lesson.title = "Late poll";
  lesson.coding = { code: first, examples: [{ id: "old", title: "Old", code: first }, { id: "new", title: "New", code: second }] };
  delete lesson.id;
  delete lesson.builtin;
  const savedLesson = await (await page.request.post("/api/teacher/lessons", { data: lesson })).json();
  await page.request.post("/api/teacher/sessions", { data: { lesson_id: savedLesson.id } });
  await page.goto("/teach");
  await page.getByRole("button", { name: "Start live coding" }).click();
  const editor = page.getByRole("textbox", { name: "Live code", exact: true });
  await expect(editor).toHaveText(first);

  // Hold the next poll: the server answers it now (the old example), the page only gets it after the
  // switch. Later polls never answer, so nothing newer can hide what the late one did.
  let release!: () => void;
  const released = new Promise<void>((r) => (release = r));
  let held!: () => void;
  const holding = new Promise<void>((r) => (held = r));
  let delivered!: () => void;
  const late = new Promise<void>((r) => (delivered = r));
  let polls = 0;
  await page.route("**/api/teacher/sessions/current", async (route) => {
    if (++polls > 1) return; // left pending
    const old = await route.fetch();
    held();
    await released;
    await route.fulfill({ response: old });
    delivered();
  });
  await holding;
  await page.getByLabel("Prepared example").selectOption("new");
  await expect(editor).toHaveText(second);
  release();
  await late;
  await page.waitForTimeout(500);
  await expect(page.getByLabel("Prepared example")).toHaveValue("new");
  await expect(editor).toHaveText(second);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("another tab switching the example keeps this tab's unsaved code recoverable", async ({ page }) => {
  await page.goto("/teach");
  await page.getByLabel("Password").fill("browser-test-only");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("link", { name: "Lessons", exact: true })).toBeVisible();
  const open = await (await page.request.get("/api/teacher/sessions/current")).json();
  if (open.session) await page.request.post(`/api/teacher/sessions/${open.session.id}/close`);
  const lessons = await (await page.request.get("/api/teacher/lessons")).json();
  const lesson = await (await page.request.get(`/api/teacher/lessons/${lessons[0].id}`)).json();
  const first = 'Console.WriteLine("Mine");';
  const second = 'Console.WriteLine("Theirs");';
  lesson.title = "Two teacher tabs";
  lesson.coding = { code: first, examples: [{ id: "mine", title: "Mine", code: first }, { id: "theirs", title: "Theirs", code: second }] };
  delete lesson.id;
  delete lesson.builtin;
  const savedLesson = await (await page.request.post("/api/teacher/lessons", { data: lesson })).json();
  const { session } = await (await page.request.post("/api/teacher/sessions", { data: { lesson_id: savedLesson.id } })).json();
  await page.goto("/teach");
  await page.getByRole("button", { name: "Start live coding" }).click();
  const editor = page.getByRole("textbox", { name: "Live code", exact: true });
  await expect(editor).toHaveText(first);

  // This tab's save is slow: it hasn't reached the server when the other tab switches.
  await page.route("**/coding/code", () => {}); // left pending
  const typed = 'Console.WriteLine("Typed here");';
  await editor.fill(typed);
  const now = await (await page.request.get("/api/teacher/sessions/current")).json();
  const other = await page.request.post(`/api/teacher/sessions/${session.id}/coding/example`, {
    data: { example_id: "theirs", close_answers: false, revision: now.coding.revision },
  });
  expect(other.ok()).toBeTruthy();

  // The next poll brings the other tab's example: it goes on screen, and what was typed here is kept to copy.
  await expect(page.getByLabel("Prepared example")).toHaveValue("theirs");
  await expect(editor).toHaveText(second);
  const notice = page.getByRole("alert").filter({ hasText: "Another tab" });
  await expect(notice).toContainText("Theirs");
  await expect(notice).toContainText(typed);
  await expect(notice.getByRole("button", { name: "Copy my code" })).toBeVisible();

  // Nothing typed here was sent to the server afterwards: the other tab's example is untouched.
  await page.waitForTimeout(1000);
  const after = await (await page.request.get("/api/teacher/sessions/current")).json();
  expect(after.coding.active_example_id).toBe("theirs");
  expect(after.coding.code).toBe(second);
  await notice.getByRole("button", { name: "Dismiss" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Another tab" })).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});
