import { expect, test, type Locator, type Page } from "@playwright/test";
import { closeOpenSession, lessonWithSlides, login, typeLastLine } from "./fixtures";

/** Drags across the drawing surface from one fraction of it to another, the way a hand draws. */
async function drag(page: Page, surface: Locator, from: [number, number], to: [number, number]) {
  const box = (await surface.boundingBox())!;
  await page.mouse.move(box.x + box.width * from[0], box.y + box.height * from[1]);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * to[0], box.y + box.height * to[1], { steps: 8 });
  await page.mouse.up();
}

test("drawing and pointing reach the projector and the class", async ({ browser }) => {
  test.setTimeout(150_000);
  const teacherContext = await browser.newContext();
  const teacher = await teacherContext.newPage();
  await login(teacher);
  await closeOpenSession(teacher);
  const lessonId = await lessonWithSlides(teacher, "Draw on the slides", ["One", "Two"]);
  const { session } = await (await teacher.request.post("/api/teacher/sessions", { data: { lesson_id: lessonId } })).json();

  // The projector is the teacher's second window; one student joins.
  const projector = await teacherContext.newPage();
  await projector.goto("/projector");
  const student = await (await browser.newContext()).newPage();
  await student.goto("/");
  await student.getByLabel("Code").fill(session.join_code);
  await student.getByRole("button", { name: "Join" }).click();
  await expect(student.locator(".topbar-name")).not.toBeEmpty();

  await teacher.goto("/teach");
  await teacher.getByRole("button", { name: "Start presentation", exact: true }).click();
  await expect(teacher.getByText("Slide 1 of 2", { exact: true })).toBeVisible();
  await expect(projector.getByRole("img", { name: /^Slide/ })).toHaveAttribute("src", /\/1\.png$/);
  await expect(student.getByRole("img", { name: /^Slide/ })).toHaveAttribute("src", /\/1\.png$/);

  // A rectangle, drawn on the teacher's laptop, is on the projector and the student's screen within a second.
  await teacher.getByRole("button", { name: "Live drawing", exact: true }).click();
  const modal = teacher.getByRole("dialog", { name: "Live drawing" });
  await expect(modal).toBeVisible();
  await expect(modal.getByRole("status").filter({ hasText: "Live" })).toBeVisible();
  await teacher.keyboard.press("2");
  await expect(modal.getByRole("button", { name: "Rectangle" })).toHaveAttribute("aria-pressed", "true");
  const surface = modal.locator(".ink-capture");
  await drag(teacher, surface, [0.2, 0.2], [0.5, 0.5]);
  await expect(modal.locator("svg .ink-item")).toHaveCount(1);
  await expect(projector.locator("svg .ink-item")).toHaveCount(1, { timeout: 1000 });
  await expect(student.locator("svg .ink-item")).toHaveCount(1, { timeout: 1000 });

  // The pointer: a red dot that follows the teacher's mouse.
  await teacher.keyboard.press("1");
  const box = (await surface.boundingBox())!;
  await teacher.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.4, { steps: 4 });
  await teacher.mouse.move(box.x + box.width * 0.65, box.y + box.height * 0.45, { steps: 4 });
  await expect(projector.locator(".ink-pointer")).toBeVisible({ timeout: 1000 });
  await expect(student.locator(".ink-pointer")).toBeVisible({ timeout: 1000 });
  // Held still on one spot while the teacher talks, it stays (a silent pointer goes after 2 s) ...
  await teacher.waitForTimeout(3000);
  await expect(projector.locator(".ink-pointer")).toBeVisible({ timeout: 500 });
  await expect(student.locator(".ink-pointer")).toBeVisible({ timeout: 500 });
  // ... and off the surface it goes at once.
  await teacher.mouse.move(box.x + box.width * 0.5, box.y - 30, { steps: 2 });
  await expect(projector.locator(".ink-pointer")).toBeHidden({ timeout: 1000 });
  await expect(student.locator(".ink-pointer")).toBeHidden({ timeout: 1000 });
  await teacher.mouse.move(box.x + box.width * 0.65, box.y + box.height * 0.45, { steps: 2 });

  // A slide change with the drawing open: the modal and the projector move to slide 2 and its (empty) drawing ...
  await teacher.keyboard.press("PageDown");
  await expect(modal.getByRole("img", { name: "Slide 2", exact: true })).toBeVisible();
  await expect(projector.getByRole("img", { name: /^Slide/ })).toHaveAttribute("src", /\/2\.png$/);
  await expect(modal.locator("svg .ink-item")).toHaveCount(0);
  await expect(projector.locator("svg .ink-item")).toHaveCount(0);
  // ... and back on slide 1 the rectangle is there again.
  await teacher.keyboard.press("PageUp");
  await expect(modal.getByRole("img", { name: "Slide 1", exact: true })).toBeVisible();
  await expect(projector.getByRole("img", { name: /^Slide/ })).toHaveAttribute("src", /\/1\.png$/);
  await expect(modal.locator("svg .ink-item")).toHaveCount(1);
  await expect(projector.locator("svg .ink-item")).toHaveCount(1);
  await expect(student.locator("svg .ink-item")).toHaveCount(1);

  await teacher.keyboard.press("Escape");
  await expect(modal).toBeHidden();

  // D opens it again; Clear takes the slide's drawing off every screen.
  await teacher.keyboard.press("d");
  await expect(modal).toBeVisible();
  await modal.getByRole("button", { name: "Clear", exact: true }).click();
  await expect(modal.locator("svg .ink-item")).toHaveCount(0);
  await expect(projector.locator("svg .ink-item")).toHaveCount(0, { timeout: 1000 });
  await expect(student.locator("svg .ink-item")).toHaveCount(0, { timeout: 1000 });
  await teacher.keyboard.press("Escape");

  // Live coding: the drawing is over the projector's own screen, mirrored in the modal. Students don't get it.
  await teacher.getByRole("radio", { name: "Live coding" }).click();
  await expect(teacher.getByRole("radio", { name: "Live coding" })).toBeChecked();
  await expect(projector.locator(".proj-code-area")).toBeVisible();
  await teacher.getByRole("button", { name: "Live drawing", exact: true }).click();
  await expect(modal.locator("iframe")).toBeVisible();
  await teacher.keyboard.press("4");
  await expect(modal.getByRole("button", { name: "Arrow" })).toHaveAttribute("aria-pressed", "true");
  await drag(teacher, modal.locator(".ink-capture"), [0.3, 0.6], [0.5, 0.4]);
  await expect(projector.locator("svg .ink-item")).toHaveCount(1, { timeout: 1000 });
  await expect(student.locator("svg .ink-item")).toHaveCount(0);
  await teacher.keyboard.press("Escape");

  // The code changes under it: the arrow would point at the wrong line, so it goes.
  await typeLastLine(teacher, "// Moved on");
  await expect(projector.locator("svg .ink-item")).toHaveCount(0);
  await closeOpenSession(teacher);
});
