/** Where the Ask page keeps its last answer for this tab. */
export const LAST_ASK = "moviepilot.last-ask";

/** Forgets it, e.g. on sign-out: its reasons quote the user's own ratings. */
export function forgetLastAsk() {
  try {
    sessionStorage.removeItem(LAST_ASK);
  } catch {
    // Storage blocked: nothing was kept.
  }
}
