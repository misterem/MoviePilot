import { useAccount } from "./AccountProvider";
import { GoogleButton } from "./GoogleButton";

/**
 * What a page that needs an account shows until the user is signed in and their answers are
 * loaded. Renders nothing once they are.
 */
export function SignInPrompt({ why }: { why: string }) {
  const { status, answers, answersFailed, reload } = useAccount();
  if (status === "signed-out") {
    return (
      <div className="sign-in-prompt">
        <p>{why}</p>
        <GoogleButton />
      </div>
    );
  }
  if (status === "unavailable" || answersFailed) {
    return (
      <>
        <p role="alert">Your account could not be loaded.</p>
        <button type="button" className="button" onClick={reload}>
          Try again
        </button>
      </>
    );
  }
  if (status === "loading" || !answers) return <p role="status">Loading…</p>;
  return null;
}
