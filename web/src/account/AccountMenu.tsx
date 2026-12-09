import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { useAccount } from "./AccountProvider";
import { GoogleButton } from "./GoogleButton";

/** The right end of the header: the account menu, or the sign-in button. */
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
      <SignedIn
        name={user.name}
        onSignOut={() => {
          setFailed(false);
          signOut().catch(() => setFailed(true));
        }}
      />
      {failed && <span role="alert">Sign-out failed. Try again.</span>}
    </div>
  );
}

/** A button with the user's initial (and name, on wider screens) that opens a small menu: My
 * movies and Sign out. It closes on choosing one, Escape, a click outside, or moving to another
 * page. */
function SignedIn({ name, onSignOut }: { name: string; onSignOut: () => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const { pathname } = useLocation();

  // Moving to another page closes the menu.
  const [shownAt, setShownAt] = useState(pathname);
  if (shownAt !== pathname) {
    setShownAt(pathname);
    setOpen(false);
  }

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    }
    function onPointer(event: PointerEvent) {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  return (
    <div className="account-menu" ref={box}>
      <button
        ref={button}
        type="button"
        className="account-button"
        aria-label={`Account: ${name}`}
        aria-expanded={open}
        aria-controls="account-menu-list"
        onClick={() => setOpen(!open)}
      >
        <span className="account-initial" aria-hidden="true">
          {name.trim().charAt(0).toUpperCase() || "?"}
        </span>
        <span className="account-name" aria-hidden="true">
          {name}
        </span>
      </button>
      {open && (
        <ul id="account-menu-list" className="account-list">
          <li>
            <Link to="/me" className="account-item" onClick={() => setOpen(false)}>
              My movies
              <span className="account-item-note">Ratings and watchlist</span>
            </Link>
          </li>
          <li>
            <button
              type="button"
              className="account-item"
              onClick={() => {
                setOpen(false);
                onSignOut();
              }}
            >
              Sign out
            </button>
          </li>
        </ul>
      )}
    </div>
  );
}
