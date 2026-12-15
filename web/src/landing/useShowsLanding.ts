import { useAccount } from "../account/AccountProvider";

/**
 * Whether the home page is the landing page: signed out, or users-ratings cannot say (e.g. EC2
 * stopped). While the account loads, a browser that was signed in last time waits for it; any
 * other shows the landing page at once.
 */
export function useShowsLanding(): boolean {
  const { status, wasSignedIn } = useAccount();
  if (status === "loading") return !wasSignedIn;
  return status === "signed-out" || status === "unavailable";
}
