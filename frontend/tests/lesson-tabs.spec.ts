import { expect, test, type Page } from "@playwright/test";

async function login(page: Page) {
  await page.goto("/teach");
  await page.getByLabel("Password", { exact: true }).fill("browser-test-only");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
}

test("the SDU logo sits beside AITA on the entry screens and the top bar", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("img", { name: "SDU", exact: true })).toBeVisible();
  await page.goto("/teach");
  await expect(page.getByRole("img", { name: "SDU", exact: true })).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill("browser-test-only");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page.getByRole("banner").getByRole("img", { name: "SDU", exact: true })).toBeVisible();
});

test("lesson tabs preserve edits and route errors to an inactive prepared example", async ({ page }) => {
  await login(page);
  await expect(page.getByRole("link", { name: "Lessons", exact: true })).toBeVisible();
  await page.goto("/teach/lessons/new");
  await page.getByLabel("Title", { exact: true }).fill("Tabbed lesson");

  // Six tabs, one panel, tied together; arrows move between them.
  const tabs = page.getByRole("tablist", { name: "Lesson parts" }).getByRole("tab");
  await expect(tabs).toHaveText(["Lesson", "Presentation0", "Live coding1", "Multiple choice0", "Open answer0", "Code0"]);
  await expect(page.getByRole("tabpanel")).toHaveCount(1);
  await page.getByRole("tab", { name: "Lesson", exact: true }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Presentation", exact: true })).toBeFocused();
  await expect(page.getByRole("tabpanel", { name: "Presentation" })).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Live coding", exact: true })).toBeFocused();
  await expect(page.getByRole("tabpanel", { name: "Live coding" })).toBeVisible();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByRole("tab", { name: "Lesson", exact: true })).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "Code", exact: true })).toHaveAttribute("aria-selected", "true");

  await page.getByRole("tab", { name: "Live coding", exact: true }).click();
  await page.getByRole("textbox", { name: "Starting code", exact: true }).fill('Console.WriteLine("one");');
  await page.getByRole("button", { name: "Add example", exact: true }).click();
  await page.getByLabel("Example title", { exact: true }).fill("Second program");
  await page.getByRole("tab", { name: "Lesson", exact: true }).click();
  await expect(page.getByLabel("Title", { exact: true })).toHaveValue("Tabbed lesson");

  // The second example has no program: Check opens it from another tab.
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await expect(page.getByRole("tab", { name: "Live coding", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByLabel("Example title", { exact: true })).toHaveValue("Second program");
  await expect(page.getByText("Write the program you will live-code in the lecture.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Example 1", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Starting code", exact: true })).toHaveText(/Console.WriteLine/);

  // Reorder, then remove with confirmation; the last example can't be removed.
  await page.getByRole("button", { name: "Move later", exact: true }).click();
  await expect(page.getByRole("list", { name: "Examples" }).getByRole("button")).toHaveText([/Second program/, /Example 1/]);
  await page.getByRole("button", { name: "Second program", exact: true }).click();
  await page.getByRole("button", { name: "Remove example", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("list", { name: "Examples" }).getByRole("button")).toHaveCount(2);
  await page.getByRole("button", { name: "Remove example", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove example" }).click();
  await expect(page.getByRole("list", { name: "Examples" }).getByRole("button")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Remove example", exact: true })).toHaveCount(0);

  // One question at a time; edits survive switching questions and tabs.
  await page.getByRole("tab", { name: "Multiple choice", exact: true }).click();
  // A type starts with one question, its feedback on AI; the teacher adds more and picks each one's feedback.
  await page.getByRole("button", { name: "Add a question", exact: true }).click();
  const feedback = page.getByRole("radiogroup", { name: "Feedback" });
  await expect(feedback.getByRole("radio", { name: "Say why, AI feedback" })).toHaveAttribute("aria-checked", "true");
  await page.getByLabel("Question", { exact: true }).fill("First question");
  await page.getByRole("button", { name: "Add question", exact: true }).click();
  await expect(page.getByRole("list", { name: "Questions" }).getByRole("button")).toHaveCount(2);
  await page.getByLabel("Question", { exact: true }).fill("Second question");
  await feedback.getByRole("radio", { name: "Just pick" }).click();
  await page.getByRole("tab", { name: "Lesson", exact: true }).click();
  await page.getByRole("tab", { name: "Multiple choice", exact: true }).click();
  await expect(page.getByLabel("Question", { exact: true })).toHaveValue("Second question");
  await expect(feedback.getByRole("radio", { name: "Just pick" })).toHaveAttribute("aria-checked", "true");
  await page.getByRole("button", { name: "Question 1", exact: true }).click();
  await expect(page.getByLabel("Question", { exact: true })).toHaveValue("First question");
  await expect(feedback.getByRole("radio", { name: "Say why, AI feedback" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByRole("button", { name: "Save", exact: true })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await expect(page.getByRole("button", { name: "Save", exact: true })).toBeInViewport();
});
