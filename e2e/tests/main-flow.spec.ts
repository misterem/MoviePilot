import { expect, test } from "@playwright/test";
import { signIn } from "./session";

// Varied stars, so the predicted match % has something to go on.
const STARS = [5, 5, 4, 5, 2, 1, 5, 4, 2, 5];

test("sign in, rate 10 movies, For you, a movie page with Why you'll like it, then Ask", async ({
  page,
}) => {
  await signIn(page, `dana${Date.now()}`);

  // Onboarding: the rate feed, one movie at a time.
  await page.goto("/rate");
  const title = page.locator("h2.movie-title");
  for (const stars of STARS) {
    const before = await title.textContent();
    await page
      .getByRole("group", { name: "Your rating" })
      .getByRole("button", { name: `${stars} of 5 stars` })
      .click();
    await expect(title).not.toHaveText(before ?? "");
  }

  // For you: a list with match %, and the top pick says why.
  await page.getByRole("navigation").getByRole("link", { name: "For you" }).click();
  const topPick = page.getByRole("article");
  await expect(topPick.getByRole("img", { name: /% match/ })).toBeVisible();
  await expect(page.locator(".for-you-grid li").first()).toBeVisible();
  await expect(topPick.getByText("A stand-in reason from the end-to-end test.")).toBeVisible();

  // The movie page: details, match % and Why you'll like it.
  const picked = await page.locator("#top-pick-title").textContent();
  await page.locator("#top-pick-title").getByRole("link").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(picked ?? "");
  await expect(page.getByRole("img", { name: /% match/ }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Why you'll like it" })).toBeVisible();
  await expect(page.getByText("On the real site, Claude writes this from your ratings.")).toBeVisible();

  // Ask: what it understood, and 3 picks with reasons.
  await page.getByRole("navigation").getByRole("link", { name: "Ask AI" }).click();
  await page.getByRole("textbox", { name: "Ask for a movie" }).fill("something funny and light");
  await page.getByRole("button", { name: /Ask/ }).click();
  await expect(page.getByText("Looking for: something funny and light.")).toBeVisible();
  await expect(page.locator(".ask-pick-title")).toHaveCount(3);
  await expect(page.getByText("Why it's for you").first()).toBeVisible();
});
