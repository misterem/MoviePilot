import { expect, test } from "@playwright/test";
import { signIn } from "./session";

test.use({ viewport: { width: 375, height: 667 }, isMobile: true, hasTouch: true });

test("on a phone, Rate's stars and buttons are on screen without scrolling", async ({ page }) => {
  await signIn(page, `pia${Date.now()}`);
  await page.goto("/rate");
  await expect(page.locator("h2.movie-title")).toBeVisible();
  const stars = page.getByRole("group", { name: "Your rating" }).getByRole("button");
  await expect(stars).toHaveCount(5);
  for (const star of await stars.all()) await expect(star).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("button", { name: "Haven't seen it" })).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("button", { name: "Add to watchlist" })).toBeInViewport({ ratio: 1 });

  // After an answer, the next movie starts at the top.
  const before = await page.locator("h2.movie-title").textContent();
  await page.getByRole("button", { name: "Haven't seen it" }).click();
  await expect(page.locator("h2.movie-title")).not.toHaveText(before ?? "");
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});
