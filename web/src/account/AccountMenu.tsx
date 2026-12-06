import { useState } from "react";
import { Link } from "react-router";
import { useAccount } from "./AccountProvider";
import { GoogleButton } from "./GoogleButton";

/** The right end of the header: who is signed in, or the sign-in button. */
export function AccountMenu() {
  const { status, user, signOut } = useAccount();
  const [failed, setFailed] = useState(false);

  if (status === "signed-out") {
    return (
      <div className="account">
        <GoogleButton />
      </div>
    );
  }
  if (status === "unavailable") {
    return (
      <div className="account">
        <span className="quiet">Sign-in is unavailable</span>
      </div>
    );
  }
  if (status !== "signed-in" || !user) return null;
  return (
    <div className="account">
      <Link to="/me" className="account-name" aria-label={`My movies, signed in as ${user.name}`}>
        {user.name}
      </Link>
      <button
        type="button"
        className="link-button"
        onClick={() => {
          setFailed(false);
          signOut().catch(() => setFailed(true));
        }}
      >
        Sign out
      </button>
      {failed && <span role="alert">Sign-out failed. Try again.</span>}
    </div>
  );
}
