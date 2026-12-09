import { expect, test } from "@playwright/test";
import { signIn } from "./session";

// scripts/e2e.sh stops the ai service before running this.
test("with the ai service down, For you still shows the list, and Ask says it has no answer @ai-down", async ({
  page,
}) => {
  await signIn(page, `lee${Date.now()}`);
  // Ten ratings through the API: onboarding is the main flow's test.
  for (let i = 1; i <= 10; i++) {
    const response = await page.request.put(`/api/users-ratings/me/ratings/${9000000 + i}`, {
      data: { stars: i % 2 ? 5 : 2 },
    });
    expect(response.ok()).toBe(true);
  }

  const explanation = page.waitForResponse((r) => r.url().includes("/api/ai/explanations/"));
  await page.goto("/");
  expect((await explanation).status()).toBeGreaterThanOrEqual(500);
  await expect(page.getByRole("article").getByRole("img", { name: /% match/ })).toBeVisible();
  await expect(page.locator(".for-you-grid li").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Why you'll like it" })).toHaveCount(0);

  await page.goto("/ask");
  await page.getByRole("textbox", { name: "Ask for a movie" }).fill("something funny and light");
  await page.getByRole("button", { name: /Ask/ }).click();
  await expect(page.getByRole("alert")).toContainText("No answer right now");
});
