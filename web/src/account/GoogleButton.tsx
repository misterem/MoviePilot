import { useEffect, useRef, useState } from "react";
import { useApi } from "../api";
import { useAccount } from "./AccountProvider";

// The parts of Google Identity Services we use. https://developers.google.com/identity/gsi/web
interface GoogleIdentity {
  accounts: {
    id: {
      initialize(options: {
        client_id: string;
        callback: (answer: { credential: string }) => void;
      }): void;
      renderButton(parent: HTMLElement, options: Record<string, string | number>): void;
      disableAutoSelect(): void;
    };
  };
}

declare global {
  interface Window {
    google?: GoogleIdentity;
  }
}

const SCRIPT = "https://accounts.google.com/gsi/client";
let loading: Promise<GoogleIdentity> | undefined;

/** Google's script, loaded once, and only when a sign-in button is shown. */
function loadGoogle(): Promise<GoogleIdentity> {
  if (window.google) return Promise.resolve(window.google);
  loading ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT;
    script.async = true;
    script.onload = () => (window.google ? resolve(window.google) : reject(new Error("no google")));
    script.onerror = () => {
      script.remove();
      loading = undefined; // The next button tries again.
      reject(new Error("Google's sign-in script did not load"));
    };
    document.head.append(script);
  });
  return loading;
}

let setUpFor: { google: GoogleIdentity; clientId: string } | undefined;
let onCredential: ((credential: string) => void) | undefined;

/**
 * Google allows one initialize() per page, but a page can show two buttons (header and page).
 * The most recently shown button handles the answer.
 */
function setUp(google: GoogleIdentity, clientId: string, handle: (credential: string) => void) {
  onCredential = handle;
  if (setUpFor?.google === google && setUpFor.clientId === clientId) return;
  google.accounts.id.initialize({
    client_id: clientId,
    callback: ({ credential }) => onCredential?.(credential),
  });
  setUpFor = { google, clientId };
}

/** Google's own "Sign in with Google" button. Its ID token is exchanged for our session. `wide`
 * makes it wider, for a page's main call to action. */
export function GoogleButton({ wide = false }: { wide?: boolean }) {
  const { signIn } = useAccount();
  const config = useApi<{ google_client_id: string | null }>("/api/users-ratings/auth/config");
  const clientId = config.data?.google_client_id;
  const box = useRef<HTMLDivElement>(null);
  const [problem, setProblem] = useState<string>();

  useEffect(() => {
    if (!clientId) return;
    let active = true;
    loadGoogle().then(
      (google) => {
        if (!active || !box.current) return;
        setUp(google, clientId, (credential) => {
          setProblem(undefined);
          signIn(credential).catch(() => setProblem("Sign-in failed. Try again."));
        });
        google.accounts.id.renderButton(box.current, {
          type: "standard",
          theme: "filled_black",
          size: "large",
          shape: "pill",
          text: "signin_with",
          // The site is in English; otherwise Google follows the browser's language.
          locale: "en",
          ...(wide ? { width: 280 } : {}),
        });
      },
      () => active && setProblem("Google sign-in could not be loaded."),
    );
    return () => {
      active = false;
    };
  }, [clientId, signIn, wide]);

  if (config.error || config.data?.google_client_id === null) {
    return <span className="quiet">Sign-in is unavailable</span>;
  }
  return (
    <span className="google-sign-in">
      <span ref={box} />
      {problem && (
        <span role="alert" className="quiet">
          {problem}
        </span>
      )}
    </span>
  );
}
