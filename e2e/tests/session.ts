import type { Page } from "@playwright/test";

/** Signs in through the test stack's fake Google: "e2e:<name>" is accepted as <name>. Google's
 * own button is not clicked, as it needs Google. The session cookie is shared with the page. */
export async function signIn(page: Page, name: string) {
  const response = await page.request.post("/api/users-ratings/auth/google", {
    data: { credential: `e2e:${name}` },
  });
  if (!response.ok()) throw new Error(`fake sign-in failed: ${response.status()}`);
}
