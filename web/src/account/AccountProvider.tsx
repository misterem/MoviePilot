import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, getJson, sendJson } from "../api";
import { forgetLastAsk } from "../ask/lastAsk";
import type { Answers, Me, MyMoviesResult } from "./types";

const API = "/api/users-ratings";

/** "unavailable": users-ratings did not answer, so we cannot tell whether someone is signed in. */
type Status = "loading" | "signed-out" | "signed-in" | "unavailable";

interface Account {
  status: Status;
  /** Whether this browser was signed in on its last visit: a guess while status is "loading". */
  wasSignedIn: boolean;
  user?: Me;
  /** Undefined while loading, or if loading failed (then answersFailed is true). */
  answers?: Answers;
  answersFailed: boolean;
  reload: () => void;
  signIn: (googleCredential: string) => Promise<void>;
  signOut: () => Promise<void>;
  rate: (tmdbId: number, stars: number) => Promise<void>;
  removeRating: (tmdbId: number) => Promise<void>;
  setWatchlist: (tmdbId: number, on: boolean) => Promise<void>;
  answerNotSeen: (tmdbId: number) => Promise<void>;
  removeNotSeen: (tmdbId: number) => Promise<void>;
}

const AccountContext = createContext<Account | null>(null);

export function useAccount(): Account {
  const account = useContext(AccountContext);
  if (!account) throw new Error("useAccount needs an AccountProvider");
  return account;
}

function toAnswers(result: MyMoviesResult): Answers {
  return {
    ratings: result.ratings.map(({ tmdb_id, stars }) => ({ tmdb_id, stars })),
    watchlist: result.watchlist.map((entry) => entry.tmdb_id),
    notSeen: result.not_seen.map((entry) => entry.tmdb_id),
  };
}

const SIGNED_IN_KEY = "moviepilot.signed-in";

/** Remembered in the browser, so the home page can guess what to show before /me answers. */
function readSignedIn(): boolean {
  try {
    return localStorage.getItem(SIGNED_IN_KEY) === "1";
  } catch {
    return false; // Storage can be blocked; then every visit starts as signed out.
  }
}

function writeSignedIn(signedIn: boolean) {
  try {
    if (signedIn) localStorage.setItem(SIGNED_IN_KEY, "1");
    else localStorage.removeItem(SIGNED_IN_KEY);
  } catch {
    // Only a guess; nothing to do.
  }
}

/** Who is signed in, and their ratings, watchlist and "haven't seen" answers. */
export function AccountProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [user, setUser] = useState<Me>();
  const [answers, setAnswers] = useState<Answers>();
  const [answersFailed, setAnswersFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [wasSignedIn] = useState(readSignedIn);

  // "unavailable" and "loading" say nothing about the session, so the guess is kept.
  useEffect(() => {
    if (status === "signed-in") writeSignedIn(true);
    if (status === "signed-out") writeSignedIn(false);
  }, [status]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let signedIn = false;
    getJson<Me>(`${API}/me`, signal)
      .then(async (me) => {
        signedIn = true;
        setUser(me);
        setStatus("signed-in");
        setAnswers(toAnswers(await getJson<MyMoviesResult>(`${API}/me/movies`, signal)));
        setAnswersFailed(false);
      })
      .catch((error: unknown) => {
        if (signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) setStatus("signed-out");
        else if (signedIn) setAnswersFailed(true);
        else setStatus("unavailable");
      });
    return () => controller.abort();
  }, [attempt]);

  const reload = useCallback(() => {
    setAnswersFailed(false);
    setAttempt((n) => n + 1);
  }, []);

  /** Runs a change; a 401 means the session ended, so the user is shown as signed out. */
  const change = useCallback(
    async (send: () => Promise<unknown>, apply: (a: Answers) => Answers) => {
      try {
        await send();
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          setUser(undefined);
          setAnswers(undefined);
          setStatus("signed-out");
        }
        throw error;
      }
      setAnswers((current) => current && apply(current));
    },
    [],
  );

  // Stable, so Google's button is set up once.
  const signIn = useCallback(async (credential: string) => {
    const me = await sendJson<Me>("POST", `${API}/auth/google`, { credential });
    setUser(me);
    setAnswers(undefined);
    setStatus("signed-in");
    setAttempt((n) => n + 1);
  }, []);

  const value = useMemo<Account>(
    () => ({
      status,
      wasSignedIn,
      user,
      answers,
      answersFailed,
      reload,
      signIn,
      signOut: async () => {
        await sendJson("POST", `${API}/auth/sign-out`);
        forgetLastAsk();
        window.google?.accounts.id.disableAutoSelect();
        setUser(undefined);
        setAnswers(undefined);
        setStatus("signed-out");
      },
      // A rating also clears "haven't seen" and the watchlist; the server does the same.
      rate: (tmdbId, stars) =>
        change(
          () => sendJson("PUT", `${API}/me/ratings/${tmdbId}`, { stars }),
          (a) => ({
            ratings: [{ tmdb_id: tmdbId, stars }, ...a.ratings.filter((r) => r.tmdb_id !== tmdbId)],
            watchlist: a.watchlist.filter((id) => id !== tmdbId),
            notSeen: a.notSeen.filter((id) => id !== tmdbId),
          }),
        ),
      removeRating: (tmdbId) =>
        change(
          () => sendJson("DELETE", `${API}/me/ratings/${tmdbId}`),
          (a) => ({ ...a, ratings: a.ratings.filter((r) => r.tmdb_id !== tmdbId) }),
        ),
      setWatchlist: (tmdbId, on) =>
        change(
          () => sendJson(on ? "PUT" : "DELETE", `${API}/me/watchlist/${tmdbId}`),
          (a) => {
            const rest = a.watchlist.filter((id) => id !== tmdbId);
            return { ...a, watchlist: on ? [tmdbId, ...rest] : rest };
          },
        ),
      answerNotSeen: (tmdbId) =>
        change(
          () => sendJson("PUT", `${API}/me/not-seen/${tmdbId}`),
          (a) => ({ ...a, notSeen: [tmdbId, ...a.notSeen.filter((id) => id !== tmdbId)] }),
        ),
      removeNotSeen: (tmdbId) =>
        change(
          () => sendJson("DELETE", `${API}/me/not-seen/${tmdbId}`),
          (a) => ({ ...a, notSeen: a.notSeen.filter((id) => id !== tmdbId) }),
        ),
    }),
    [status, wasSignedIn, user, answers, answersFailed, reload, change, signIn],
  );

  return <AccountContext.Provider value={value}>{children}</AccountContext.Provider>;
}
