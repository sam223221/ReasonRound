import { expect, test, type Page, type Route } from "@playwright/test";
import { closeOpenSession, lessonWithSlides, login, makeDeck, typeLastLine } from "./fixtures";

test("lesson takes a PDF deck and the session offers a Presentation part", async ({ page }) => {
  test.setTimeout(120_000);
  await login(page);
  await closeOpenSession(page);

  // Duplicate the built-in lesson and name the copy.
  await page.goto("/teach/lessons/builtin-interfaces");
  await page.getByRole("link", { name: "Duplicate", exact: true }).click();
  await page.getByLabel("Title", { exact: true }).fill("Interfaces with slides");

  // The Presentation tab comes right after Lesson. Upload a three-slide PDF whose name isn't Latin-1.
  const tabs = page.getByRole("tablist", { name: "Lesson parts" }).getByRole("tab");
  await expect(tabs.nth(1)).toHaveAccessibleName("Presentation");
  await page.getByRole("tab", { name: "Presentation", exact: true }).click();
  const deck = await makeDeck(page, ["One", "Two", "Three"]);
  await page.getByLabel("Slides", { exact: true }).setInputFiles({ name: "Uge 5 – interfaces.pdf", mimeType: "application/pdf", buffer: deck });
  await expect(page.getByText("3 slides", { exact: true })).toBeVisible();
  await expect(page.getByText("Uge 5 – interfaces.pdf", { exact: true })).toBeVisible();
  const thumbnails = page.getByRole("img", { name: /^Slide \d+$/ });
  await expect(thumbnails).toHaveCount(3);
  await expect(page.getByRole("img", { name: "Slide 3", exact: true })).toHaveJSProperty("naturalWidth", 1920);

  // Save compiles and tests the lesson's C# first, which takes a while.
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText(/^Saved\./)).toBeVisible({ timeout: 60_000 });

  // A session on it offers the slides, between the lobby and the live coding.
  await page.getByRole("link", { name: "Lessons", exact: true }).click();
  await page
    .getByRole("row", { name: /Interfaces with slides/ })
    .getByRole("button", { name: "Start session" })
    .click();
  const parts = page.getByRole("radiogroup", { name: "Part of the session" }).getByRole("radio");
  await expect(parts).toHaveText(["Lobby", "Presentation", "Live coding", "Exercises", "Survey"]);
  await closeOpenSession(page);

  // The built-in lesson has no slides, so its session has no Presentation part.
  await page.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } });
  await page.goto("/teach");
  await expect(parts).toHaveText(["Lobby", "Live coding", "Exercises", "Survey"]);
  await closeOpenSession(page);
});

/** The live code ends with `line`. CodeMirror draws only the lines in view, so it goes to the end first. */
async function expectLastLine(page: Page, line: string) {
  const editor = page.getByRole("textbox", { name: "Live code", exact: true });
  await editor.click();
  await page.keyboard.press("ControlOrMeta+End");
  await expect(editor.locator(".cm-line").last()).toHaveText(line);
}

test("the class follows the slides and the slide survives live coding", async ({ browser }) => {
  test.setTimeout(150_000);
  const teacherContext = await browser.newContext();
  const teacher = await teacherContext.newPage();
  await login(teacher);
  await closeOpenSession(teacher);
  const lessonId = await lessonWithSlides(teacher, "Follow the slides", ["One", "Two", "Three"]);
  const { session } = await (await teacher.request.post("/api/teacher/sessions", { data: { lesson_id: lessonId } })).json();

  // The projector is the teacher's second window; one student joins.
  const projector = await teacherContext.newPage();
  await projector.goto("/projector");
  const student = await (await browser.newContext()).newPage();
  await student.goto("/");
  await student.getByLabel("Code").fill(session.join_code);
  await student.getByRole("button", { name: "Join" }).click();
  await expect(student.locator(".topbar-name")).not.toBeEmpty();

  // The lobby's main job is the slides when the lesson has them.
  await teacher.goto("/teach");
  await teacher.getByRole("button", { name: "Start presentation", exact: true }).click();
  await expect(teacher.getByRole("radio", { name: "Presentation" })).toBeChecked();
  await expect(teacher.getByText("Slide 1 of 3", { exact: true })).toBeVisible();

  // Next with the button, then with the arrow key, as a clicker sends it.
  await teacher.getByRole("button", { name: "Next", exact: true }).click();
  await expect(teacher.getByText("Slide 2 of 3", { exact: true })).toBeVisible();
  await teacher.keyboard.press("ArrowRight");
  await expect(teacher.getByText("Slide 3 of 3", { exact: true })).toBeVisible();
  await expect(projector.getByRole("img", { name: /^Slide/ })).toHaveAttribute("src", /\/3\.png$/);
  await expect(student.getByRole("img", { name: /^Slide/ })).toHaveAttribute("src", /\/3\.png$/);

  // Back with PageUp.
  await teacher.keyboard.press("PageUp");
  await expect(teacher.getByText("Slide 2 of 3", { exact: true })).toBeVisible();
  await expect(projector.getByRole("img", { name: /^Slide/ })).toHaveAttribute("src", /\/2\.png$/);

  // Live coding and back: the slide is where it was left, and so is the code.
  await teacher.getByRole("radio", { name: "Live coding" }).click();
  await typeLastLine(teacher, "// Typed in class");
  await teacher.getByRole("radio", { name: "Presentation" }).click();
  await expect(teacher.getByText("Slide 2 of 3", { exact: true })).toBeVisible();
  await expect(projector.getByRole("img", { name: /^Slide/ })).toHaveAttribute("src", /\/2\.png$/);
  await teacher.getByRole("radio", { name: "Live coding" }).click();
  await expectLastLine(teacher, "// Typed in class");

  // The projector's lobby carries SDU's logo.
  await teacher.getByRole("radio", { name: "Lobby" }).click();
  await expect(projector.locator('img[alt="SDU"]')).toBeVisible();
  await closeOpenSession(teacher);
});

test("code typed just before a part switch is there on coming straight back, even when the save is slow", async ({ page }) => {
  await login(page);
  await closeOpenSession(page);
  await page.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } });
  await page.goto("/teach");
  await page.getByRole("button", { name: "Start live coding", exact: true }).click();
  await typeLastLine(page, "// Typed just before");

  // Lecture-hall Wi-Fi: the save takes a second and a half to reach the server.
  await page.route("**/coding/code", async (route) => {
    await new Promise((r) => setTimeout(r, 1500));
    await route.continue();
  });
  await page.getByRole("radio", { name: "Exercises" }).click();
  await expect(page.getByRole("radio", { name: "Exercises" })).toBeChecked();
  await page.getByRole("radio", { name: "Live coding" }).click();
  await expect(page.getByRole("radio", { name: "Live coding" })).toBeChecked();
  await expectLastLine(page, "// Typed just before");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await closeOpenSession(page);
});

test("a failed save keeps the room in live coding, with the typed code still in the editor", async ({ page }) => {
  await login(page);
  await closeOpenSession(page);
  await page.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } });
  await page.goto("/teach");
  await page.getByRole("button", { name: "Start live coding", exact: true }).click();
  await page.route("**/coding/code", (route) => route.fulfill({ status: 500, body: "" }));
  await typeLastLine(page, "// Not saved yet");

  await page.getByRole("radio", { name: "Exercises" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Your code isn't saved, so the room didn't move. Press again to move without saving it." }),
  ).toBeVisible();
  await expect(page.getByRole("radio", { name: "Live coding" })).toBeChecked();
  expect((await (await page.request.get("/api/teacher/sessions/current")).json()).session.part).toBe("coding");
  await expectLastLine(page, "// Not saved yet");

  // Pressed again while the save still fails: the teacher has been told, and the room moves (never trapped).
  await page.getByRole("radio", { name: "Exercises" }).click();
  await expect(page.getByRole("radio", { name: "Exercises" })).toBeChecked();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await closeOpenSession(page);
});

test("after a save that worked, the next failed save keeps the room in live coding again", async ({ page }) => {
  await login(page);
  await closeOpenSession(page);
  await page.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } });
  await page.goto("/teach");
  await page.getByRole("button", { name: "Start live coding", exact: true }).click();
  const refused = page.getByRole("alert").filter({ hasText: "Your code isn't saved, so the room didn't move." });
  const failing = (route: Route) => route.fulfill({ status: 500, body: "" });

  await page.route("**/coding/code", failing);
  await typeLastLine(page, "// First try");
  await page.getByRole("radio", { name: "Exercises" }).click();
  await expect(refused).toBeVisible();

  // The Wi-Fi comes back and the next edit saves: the warning is over.
  await page.unroute("**/coding/code", failing);
  await typeLastLine(page, "// Saved this time");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await expect(refused).toBeHidden();

  // It drops again: the next press is refused again, rather than moving the room with the code unsaved.
  await page.route("**/coding/code", failing);
  await typeLastLine(page, "// Not saved again");
  await page.getByRole("radio", { name: "Exercises" }).click();
  await expect(refused).toBeVisible();
  await expect(page.getByRole("radio", { name: "Live coding" })).toBeChecked();
  expect((await (await page.request.get("/api/teacher/sessions/current")).json()).session.part).toBe("coding");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await closeOpenSession(page);
});

test("slide keys do nothing behind the Close session dialog", async ({ page }) => {
  test.setTimeout(120_000);
  await login(page);
  await closeOpenSession(page);
  const lessonId = await lessonWithSlides(page, "Keys behind a dialog", ["One", "Two"]);
  await page.request.post("/api/teacher/sessions", { data: { lesson_id: lessonId } });
  await page.goto("/teach");
  await page.getByRole("button", { name: "Start presentation", exact: true }).click();
  await expect(page.getByText("Slide 1 of 2", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Close session", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Close the session?" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("PageDown");
  await page.keyboard.press("ArrowRight");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("Slide 1 of 2", { exact: true })).toBeVisible();
  expect((await (await page.request.get("/api/teacher/sessions/current")).json()).presentation.slide).toBe(0);

  // Closed again, the keys move the slides.
  await page.keyboard.press("PageDown");
  await expect(page.getByText("Slide 2 of 2", { exact: true })).toBeVisible();
  await closeOpenSession(page);
});
