import { expect, test } from "@playwright/test";
import { signIn } from "./session";

test("a visitor's home is the landing page; once signed in, it is For you", async ({ page }) => {
  await page.goto("/");
  const main = page.getByRole("main");
  await expect(
    main.getByRole("heading", {
      level: 1,
      name: "Know how much you'll like a movie before you press play.",
    }),
  ).toBeVisible();
  await expect(
    main.getByRole("link", { name: "Ask AI: ask for a movie in your own words" }),
  ).toBeVisible();
  await expect(main.getByRole("heading", { name: "Popular now" })).toBeVisible();
  await expect(page.locator(".landing-rail-card").first()).toBeVisible();
  await expect(page.getByRole("navigation").getByRole("link", { name: "Home" })).toBeVisible();

  await signIn(page, `kim${Date.now()}`);
  await page.reload();
  await expect(main.getByRole("heading", { level: 1, name: "For you" })).toBeVisible();
  await expect(page.getByRole("navigation").getByRole("link", { name: "For you" })).toBeVisible();
});
