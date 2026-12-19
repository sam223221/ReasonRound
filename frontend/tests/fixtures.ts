import { expect, type Page } from "@playwright/test";

const escape = (s: string) => s.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

/**
 * A slide deck as a PDF: one 1600×900 page per string, the string set large in the middle of it. Rendered
 * in a tab of its own, so `page` stays where the test left it.
 */
export async function makeDeck(page: Page, slides: string[]): Promise<Buffer> {
  const tab = await page.context().newPage();
  try {
    await tab.setContent(`<!doctype html>
      <style>
        @page { size: 1600px 900px; margin: 0; }
        html, body { margin: 0; }
        section {
          display: flex; align-items: center; justify-content: center;
          width: 1600px; height: 900px; break-after: page;
          background: #ffffff; color: #0e1310; font: 700 220px system-ui, sans-serif;
        }
        section:last-child { break-after: auto; }
      </style>
      ${slides.map((s) => `<section>${escape(s)}</section>`).join("")}`);
    return await tab.pdf({ width: "1600px", height: "900px", printBackground: true });
  } finally {
    await tab.close();
  }
}

export async function login(page: Page) {
  await page.goto("/teach");
  await page.getByLabel("Password", { exact: true }).fill("browser-test-only");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  // The top bar's link, not the Lessons heading: an earlier test may have left a session open, which /teach shows instead.
  await expect(page.getByRole("link", { name: "Lessons", exact: true })).toBeVisible();
}

export async function closeOpenSession(page: Page) {
  const open = await (await page.request.get("/api/teacher/sessions/current")).json();
  if (open.session) await page.request.post(`/api/teacher/sessions/${open.session.id}/close`);
}

/** A copy of the built-in lesson with `slides` as its deck, saved through the API (presentation.spec.ts covers the editor). */
export async function lessonWithSlides(page: Page, title: string, slides: string[]): Promise<string> {
  const pdf = await makeDeck(page, slides);
  const upload = await page.request.post("/api/teacher/slides", {
    data: pdf,
    headers: { "X-Filename": "deck.pdf", "Content-Type": "application/pdf" },
  });
  expect(upload.ok()).toBeTruthy();
  const deck = await upload.json();
  const lesson = await (await page.request.get("/api/teacher/lessons/builtin-interfaces")).json();
  delete lesson.id;
  delete lesson.builtin;
  lesson.title = title;
  lesson.presentation = { deck: deck.deck, name: deck.name, count: deck.count };
  // Saving compiles and tests the lesson's C# first, which takes a while.
  const saved = await page.request.post("/api/teacher/lessons", { data: lesson, timeout: 90_000 });
  expect(saved.ok()).toBeTruthy();
  return (await saved.json()).id;
}

/** Types `line` as a new last line of the teacher's live code. */
export async function typeLastLine(page: Page, line: string) {
  await page.getByRole("textbox", { name: "Live code", exact: true }).click();
  await page.keyboard.press("ControlOrMeta+End");
  await page.keyboard.press("Enter");
  await page.keyboard.type(line);
}

/** Puts the live-coding cursor on line `n` of the teacher's code (by its line number): where the next ask's answers go. */
export async function pointAtLine(page: Page, n: number) {
  await page.locator(".room-code .cm-lineNumbers .cm-gutterElement").getByText(String(n), { exact: true }).click();
  await expect(page.getByText(`Answers go after line ${n}`)).toBeVisible();
}
