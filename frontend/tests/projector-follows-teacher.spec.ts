import { expect, test, type Page } from "@playwright/test";
import { closeOpenSession, login } from "./fixtures";

const LINES = 44;
const program = [
  "using System;",
  "",
  "class Program",
  "{",
  "    static void Main()",
  "    {",
  ...Array.from({ length: LINES - 8 }, (_, i) => `        Console.WriteLine("Step ${i + 1}: the total so far is " + (${i} * ${i + 1}) + " apples and pears");`),
  "    }",
  "}",
].join("\n");

/** A session in live coding with a 44-line program on the board. Returns the session's API base. */
async function openLongProgram(page: Page) {
  await login(page);
  await closeOpenSession(page);
  // The built-in lesson, with the long program typed over its example: no lesson to save (and no C# to compile).
  const { session } = await (await page.request.post("/api/teacher/sessions", { data: { lesson_id: "builtin-interfaces" } })).json();
  const base = `/api/teacher/sessions/${session.id}`;
  expect((await page.request.post(`${base}/part`, { data: { part: "coding" } })).ok()).toBeTruthy();
  expect((await page.request.put(`${base}/coding/code`, { data: { code: program } })).ok()).toBeTruthy();
  return base;
}

const area = (page: Page) => page.locator(".proj-code-area");
const projectorPx = (page: Page) => area(page).locator("pre").evaluate((el) => parseFloat(getComputedStyle(el).fontSize));

/** The first and last line numbers wholly inside the projector's code area. */
const projectorLines = (page: Page) =>
  area(page).evaluate((el) => {
    const box = el.getBoundingClientRect();
    const inside = [...el.querySelectorAll<HTMLElement>(".code-line")].filter((l) => {
      const r = l.getBoundingClientRect();
      return r.top >= box.top - 0.5 && r.bottom <= box.bottom + 0.5;
    });
    return { first: Number(inside[0]?.dataset.line), last: Number(inside.at(-1)?.dataset.line) };
  });

/**
 * The same, in the teacher's copy: the line numbers in the gutter wholly inside the editor's scroller, measured
 * in the projector's pixels (the copy is scaled down), with the same half-pixel allowance as on the wall.
 */
const teacherLines = (page: Page) =>
  page.locator(".room-board .cm-scroller").evaluate((el) => {
    const box = el.getBoundingClientRect();
    const k = box.height / el.offsetHeight;
    const inside = [...el.querySelectorAll<HTMLElement>(".cm-lineNumbers .cm-gutterElement")].filter((g) => {
      const r = g.getBoundingClientRect();
      const [top, bottom] = [(r.top - box.top) / k, (r.bottom - box.top) / k];
      return /^\d+$/.test(g.textContent ?? "") && r.height > 0 && top >= -0.5 && bottom <= el.clientHeight + 0.5;
    });
    return { first: Number(inside[0]?.textContent), last: Number(inside.at(-1)?.textContent) };
  });

/** "same" once the teacher's copy and the projector show the same lines; until then, both (so a failure says what differs). */
async function sameLines(teacher: Page, projector: Page) {
  const [wall, copy] = await Promise.all([projectorLines(projector), teacherLines(teacher)]);
  return wall.first === copy.first && wall.last === copy.last ? "same" : JSON.stringify({ wall, copy });
}

/** Every line of the program is inside the projector's code area: no overflow either way, last line on screen. */
async function expectAllLinesFit(page: Page) {
  const fit = await area(page).evaluate((el) => {
    const pre = el.querySelector("pre")!;
    const box = el.getBoundingClientRect();
    const last = el.querySelector<HTMLElement>(".code-line:last-child")!.getBoundingClientRect();
    return { tall: el.scrollHeight - el.clientHeight, wide: pre.scrollWidth - pre.clientWidth, lastInside: last.bottom <= box.bottom + 0.5 };
  });
  expect(fit.tall).toBeLessThanOrEqual(0);
  expect(fit.wide).toBeLessThanOrEqual(0);
  expect(fit.lastInside).toBe(true);
}

test("the teacher's editor is a small copy of the projector: same lines, same size, the projector follows", async ({ browser }) => {
  const context = await browser.newContext();
  const teacher = await context.newPage();
  await teacher.setViewportSize({ width: 1440, height: 1000 });
  const base = await openLongProgram(teacher);

  // No projector open yet: the size can't have been measured, and the readout says so instead of a number.
  await teacher.goto("/teach");
  await expect(teacher.getByRole("toolbar", { name: "Code size" }).getByRole("status")).toHaveText("No projector");

  // The projector is the teacher's second window, on a 1366x768 screen.
  const projector = await context.newPage();
  await projector.setViewportSize({ width: 1366, height: 768 });
  await projector.goto("/projector");
  await expect(area(projector).locator(".code-line")).toHaveCount(LINES);

  await teacher.goto("/teach");
  await expect(teacher.getByRole("radio", { name: "Live coding" })).toBeChecked();
  const board = teacher.locator(".room-board");
  await expect(board).toBeVisible();

  // The code size is the teacher's control now: on the laptop, not on the wall.
  await expect(projector.getByRole("toolbar", { name: "Code size" })).toHaveCount(0);
  const toolbar = teacher.getByRole("toolbar", { name: "Code size" });
  const size = toolbar.getByRole("status");
  const zoomIn = toolbar.getByRole("button", { name: "Zoom in" });
  const zoomOut = toolbar.getByRole("button", { name: "Zoom out" });
  const fit = toolbar.getByRole("button", { name: "Fit code" });
  const reset = toolbar.getByRole("button", { name: "Reset code size" });
  await expect(size).toHaveText("24 px");
  await expect(reset).toBeDisabled();

  // The teacher's board has the shape of the projector's code area, and the same lines on it.
  const shapes = async () => {
    const wall = await area(projector).evaluate((el) => el.clientWidth / el.clientHeight);
    const copy = await board.evaluate((el) => el.getBoundingClientRect().width / el.getBoundingClientRect().height);
    return Math.abs(wall - copy) / wall;
  };
  await expect.poll(shapes).toBeLessThan(0.01);
  await expect.poll(() => sameLines(teacher, projector)).toBe("same");
  expect((await projectorLines(projector)).first).toBe(1);
  await teacher.screenshot({ path: "/tmp/aita-follow/teacher-top.png" });
  await projector.screenshot({ path: "/tmp/aita-follow/projector-top.png" });

  // Scrolling on the laptop scrolls the wall: the same first and last line, at once.
  await board.hover();
  await teacher.mouse.wheel(0, 400);
  await expect.poll(() => teacherLines(teacher).then((l) => l.first)).toBeGreaterThan(5);
  await expect.poll(() => sameLines(teacher, projector), { timeout: 1500 }).toBe("same");
  await teacher.screenshot({ path: "/tmp/aita-follow/teacher-scrolled.png" });
  await projector.screenshot({ path: "/tmp/aita-follow/projector-scrolled.png" });

  // Larger code: the projector's code grows, the teacher's copy with it, and the size shown is the wall's.
  await zoomIn.click();
  await expect.poll(() => projectorPx(projector)).toBe(26);
  await expect(size).toHaveText("26 px");
  await expect(reset).toBeEnabled();
  await expect.poll(() => sameLines(teacher, projector)).toBe("same");
  await zoomOut.click();
  await zoomOut.click();
  await expect.poll(() => projectorPx(projector)).toBe(22);
  await expect(size).toHaveText("22 px");
  await expect.poll(() => sameLines(teacher, projector)).toBe("same");

  // Fit: every line on the wall, and every line in the copy.
  await fit.click();
  await expect(fit).toHaveAttribute("aria-pressed", "true");
  await expect(size).toHaveText(/^Fit · \d+ px$/);
  await expect.poll(async () => (await projectorPx(projector)) < 22).toBe(true);
  await expectAllLinesFit(projector);
  await expect.poll(() => teacherLines(teacher)).toEqual({ first: 1, last: LINES });
  await projector.screenshot({ path: "/tmp/aita-follow/projector-fit.png" });
  await teacher.screenshot({ path: "/tmp/aita-follow/teacher-fit.png" });

  // A projector window reopened mid-lecture comes back where the teacher is.
  await reset.click();
  await expect(size).toHaveText("24 px");
  // The copy has grown back from Fit (some lines are off the board again) before the teacher scrolls it.
  await expect.poll(() => teacherLines(teacher).then((l) => l.last)).toBeLessThan(LINES);
  await board.hover();
  await teacher.mouse.wheel(0, 300);
  await expect.poll(() => teacherLines(teacher).then((l) => l.first)).toBeGreaterThan(1);
  await expect.poll(() => sameLines(teacher, projector)).toBe("same");
  const where = await teacherLines(teacher);
  await projector.reload();
  await expect.poll(() => projectorLines(projector)).toEqual(where);

  // Asking the class: the gap goes into both, the teacher's copy brings it into view, the wall follows.
  await board.hover();
  await teacher.mouse.wheel(0, -2000);
  await expect.poll(() => teacherLines(teacher).then((l) => l.first)).toBe(1);
  expect((await teacher.request.post(`${base}/coding/ask`, { data: { prompt: "What does the last step print?", after_line: 38 } })).ok()).toBeTruthy();
  const gap = teacher.locator(".room-board .cm-gap-row");
  await expect(gap).toBeVisible({ timeout: 5000 });
  await expect(gap).toHaveText("// ___");
  await expect(area(projector).locator('[data-line="39"] .proj-gap-no')).toBeInViewport();
  await expect(gap).toBeInViewport();
  // The wall's first line is the teacher's: the gap is one row on both, so the rows line up.
  await expect.poll(async () => (await projectorLines(projector)).first).toBe((await teacherLines(teacher)).first);
  await teacher.screenshot({ path: "/tmp/aita-follow/teacher-ask.png" });
  await projector.screenshot({ path: "/tmp/aita-follow/projector-ask.png" });

  // The projector no longer moves on its own: the teacher scrolls back to the top and it follows.
  await board.hover();
  await teacher.mouse.wheel(0, -2000);
  await expect.poll(() => projectorLines(projector).then((l) => l.first)).toBe(1);

  await teacher.request.post(`${base}/coding/close`);
  await context.close();
});
