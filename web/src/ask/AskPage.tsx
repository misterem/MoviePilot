import { type FormEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useAccount } from "../account/AccountProvider";
import { Progress } from "../account/Progress";
import { WatchlistButton } from "../account/WatchlistButton";
import { SignInPrompt } from "../account/SignInPrompt";
import { RATINGS_FOR_A_LIST } from "../account/types";
import { ApiError, sendJson } from "../api";
import { runtime } from "../movies/format";
import { Poster } from "../movies/Poster";
import { MatchTicket } from "../recommendations/Match";
import { useMatchMethod } from "../recommendations/method";
import { Sparkle } from "../Sparkle";
import { usePageTitle } from "../usePageTitle";
import { forgetLastAsk, LAST_ASK } from "./lastAsk";
import type { AskResult, Pick } from "./types";

const ASK = "/api/ai/agent/ask";
// The agent answers within 15 s; a little more for the network.
const TIMEOUT_MS = 20_000;
const EXAMPLE = "Something like Arrival but lighter, under 2 h";
// The last answer, so going to a movie and back still shows it. Only for the user who asked;
// signing out forgets it.
interface Asked {
  userId: number;
  request: string;
  result: AskResult;
}

type State =
  | { kind: "idle" }
  | { kind: "asking" }
  | { kind: "answered"; result: AskResult }
  | { kind: "failed"; status: number; code?: string };

/** "What should I watch?": a request in plain words, answered with 3-5 picks and reasons. */
export function AskPage() {
  usePageTitle("Ask");
  const { user, answers } = useAccount();
  return (
    <>
      <h1>What should I watch?</h1>
      <SignInPrompt why="Sign in and rate a few movies, then ask for what to watch in your own words." />
      {user && answers && answers.ratings.length < RATINGS_FOR_A_LIST && (
        <>
          <Progress rated={answers.ratings.length} />
          <p>
            <Link to="/rate" className="button button-link">
              Rate movies
            </Link>
          </p>
        </>
      )}
      {user && answers && answers.ratings.length >= RATINGS_FOR_A_LIST && <Ask userId={user.id} />}
    </>
  );
}

function Ask({ userId }: { userId: number }) {
  const [method] = useMatchMethod();
  const [last] = useState(() => remembered(userId));
  const [request, setRequest] = useState(last?.request ?? "");
  const [state, setState] = useState<State>(
    last ? { kind: "answered", result: last.result } : { kind: "idle" },
  );
  const controller = useRef<AbortController>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  // The box grows with the request, so a long one stays readable on a phone (CSS caps it).
  useLayoutEffect(() => {
    const field = box.current;
    if (!field) return;
    field.style.height = "auto";
    // scrollHeight leaves out the border, which the box's height includes.
    const border = field.offsetHeight - field.clientHeight;
    field.style.height = `${field.scrollHeight + border}px`;
  }, [request]);
  useEffect(() => () => controller.current?.abort(), []);

  async function ask(event: FormEvent) {
    event.preventDefault();
    const text = request.trim();
    if (state.kind === "asking" || text.length < 3) return;
    controller.current?.abort();
    controller.current = new AbortController();
    const signal = controller.current.signal;
    setState({ kind: "asking" });
    try {
      const result = await sendJson<AskResult>(
        "POST",
        ASK,
        // As on For you: "collaborative" is left out, so the default is used without the model.
        { request: text, method: method === "collaborative" ? undefined : method },
        { timeout: TIMEOUT_MS, signal },
      );
      remember({ userId, request: text, result });
      setState({ kind: "answered", result });
    } catch (error) {
      if (signal.aborted) return; // Left the page. A timeout is shown like any failure.
      setState(
        error instanceof ApiError
          ? { kind: "failed", status: error.status, code: error.code }
          : { kind: "failed", status: 0 },
      );
    }
  }

  const asking = state.kind === "asking";
  return (
    <>
      <p className="quiet ask-intro">
        Ask in your own words. AI picks from movies you haven't rated, based on your ratings.
      </p>
      <form className="search-row ask-form" onSubmit={ask}>
        <textarea
          ref={box}
          className="field search-field ask-field"
          aria-label="Ask for a movie"
          placeholder={EXAMPLE}
          maxLength={200}
          rows={1}
          enterKeyHint="send"
          value={request}
          // One line of text: a pasted line break becomes a space.
          onChange={(event) => setRequest(event.target.value.replace(/\s*\n\s*/g, " "))}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.nativeEvent.isComposing) {
              event.preventDefault();
              event.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <button type="submit" className="button ask-button" aria-disabled={asking}>
          <Sparkle className="ask-sparkle" />
          {asking ? "Asking…" : "Ask"}
        </button>
      </form>
      {state.kind === "asking" && <Asking />}
      {state.kind === "failed" && <Failed status={state.status} code={state.code} />}
      {state.kind === "answered" && <Answer result={state.result} />}
    </>
  );
}

function Asking() {
  return (
    <>
      <p role="status" className="quiet ask-summary">
        Finding picks for you. This can take up to 15 seconds.
      </p>
      <div className="ask-picks" aria-hidden="true">
        {[1, 2, 3].map((n) => (
          <div key={n} className="ask-pick ask-pick-loading">
            <span className="poster" />
            <div className="why-loading">
              <span />
              <span />
              <span />
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

function Failed({ status, code }: { status: number; code?: string }) {
  const message =
    status === 429
      ? code === "daily_limit_reached"
        ? "Ask has reached its limit for today. Try again tomorrow."
        : "You have asked a lot this hour. Try again later."
      : status === 422
        ? `Ask about movies, for example: "${EXAMPLE}".`
        : status === 401
          ? "Your session has ended. Sign in again."
          : "No answer right now. Try again, or see what is For you.";
  return (
    <p role="alert" className="ask-summary">
      {message} {status !== 429 && status !== 422 && status !== 401 && <Link to="/">For you</Link>}
    </p>
  );
}

function Answer({ result }: { result: AskResult }) {
  return (
    <>
      <p className="quiet ask-summary">Looking for: {result.summary.replace(/[.\s]+$/, "")}.</p>
      {result.picks.length === 0 ? (
        <p>Nothing fits all of that. Try asking with fewer limits.</p>
      ) : (
        <ol className="ask-picks">
          {result.picks.map((pick) => (
            <li key={pick.tmdb_id}>
              <AskPick pick={pick} />
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

function AskPick({ pick }: { pick: Pick }) {
  const { answers, setWatchlist } = useAccount();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const onWatchlist = answers?.watchlist.includes(pick.tmdb_id) ?? false;
  const facts = [pick.year, pick.runtime && runtime(pick.runtime)].filter(Boolean).join(", ");

  async function toggle() {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    try {
      await setWatchlist(pick.tmdb_id, !onWatchlist);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="ask-pick">
      <Link to={`/movies/${pick.tmdb_id}`} tabIndex={-1} aria-hidden="true">
        <Poster title={pick.title} path={pick.poster_path} size="w342" />
      </Link>
      <div className="ask-pick-text">
        <div className="ask-pick-head">
          <MatchTicket pct={pick.match_pct} size="medium" />
          <h2 className="ask-pick-title">
            <Link to={`/movies/${pick.tmdb_id}`}>{pick.title}</Link>
          </h2>
          {facts && <span className="quiet">{facts}</span>}
        </div>
        <div className="ask-why">
          <h3 className="ask-why-title">
            <Sparkle />
            Why it's for you
          </h3>
          <p className="ask-pick-reason">{pick.reason}</p>
        </div>
        <div className="movie-actions-row">
          <WatchlistButton onWatchlist={onWatchlist} busy={busy} onClick={toggle} />
        </div>
        {failed && <p role="alert">That was not saved. Try again.</p>}
      </div>
    </article>
  );
}

function remembered(userId: number): Asked | null {
  try {
    const value = sessionStorage.getItem(LAST_ASK);
    const asked = value ? (JSON.parse(value) as Asked) : null;
    if (asked?.userId === userId) return asked;
    forgetLastAsk(); // Another user's.
    return null;
  } catch {
    return null;
  }
}

function remember(asked: Asked) {
  try {
    sessionStorage.setItem(LAST_ASK, JSON.stringify(asked));
  } catch {
    // Not remembered; the answer is still shown.
  }
}
