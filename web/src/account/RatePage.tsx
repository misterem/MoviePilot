import { type MouseEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { getJson, useApi } from "../api";
import { MISSING, runtime } from "../movies/format";
import { Poster } from "../movies/Poster";
import type { MovieDetail, MoviePageResult, MovieSummary } from "../movies/types";
import { RECOMMENDER, type ToRateList } from "../recommendations/types";
import { usePageTitle } from "../usePageTitle";
import { useAccount } from "./AccountProvider";
import { Progress } from "./Progress";
import { SignInPrompt } from "./SignInPrompt";
import { Stars } from "./Stars";
import type { Answers } from "./types";

const PAGE_SIZE = 50;

/** One movie at a time: rate it, say you have not seen it, or save it for later. */
export function RatePage() {
  usePageTitle("Rate");
  const { user, answers } = useAccount();
  return (
    <>
      <h1 className={answers ? "visually-hidden" : undefined}>Rate movies</h1>
      <SignInPrompt why="Sign in to rate movies and build your list." />
      {user && answers && <RateFeed userId={user.id} answers={answers} />}
    </>
  );
}

/** An answer given on this visit to Rate, so it can be undone. */
type Answered = { tmdbId: number; title: string; kind: "rating" | "notSeen" | "watchlist" };

/** What Undo needs, kept while the user reads a movie's page, so coming back does not lose it. */
type Visit = { history: Answered[]; again?: number };

const KINDS: unknown[] = ["rating", "notSeen", "watchlist"] satisfies Answered["kind"][];

/**
 * The visit saved in this Rate entry of the browser history when a movie page was opened from
 * it, so only going back to that entry continues it: Rate opened any other way starts a new one.
 * Anything else, or another user's visit, is ignored.
 */
function savedVisit(state: unknown, userId: number): Visit {
  const saved = (state as { rateVisit?: Record<string, unknown> } | null)?.rateVisit;
  if (saved?.userId !== userId || !Array.isArray(saved.history)) return { history: [] };
  const history = (saved.history as Partial<Answered>[]).filter(
    (a) => typeof a?.tmdbId === "number" && typeof a.title === "string" && KINDS.includes(a.kind),
  ) as Answered[];
  return { history, again: typeof saved.again === "number" ? saved.again : undefined };
}

function RateFeed({ userId, answers }: { userId: number; answers: Answers }) {
  const { removeRating, removeNotSeen, setWatchlist } = useAccount();
  const answered = new Set([
    ...answers.ratings.map((r) => r.tmdb_id),
    ...answers.notSeen,
    ...answers.watchlist,
  ]);
  const next = useNextMovie(userId, answered);
  // After the first answer, the keyboard continues at the next movie's title.
  const [answeredHere, setAnsweredHere] = useState(false);
  // Undo goes back through this visit's answers, newest first, showing each movie again.
  // Back from a movie page, the visit saved when it was opened goes on.
  const location = useLocation();
  const navigate = useNavigate();
  const [saved] = useState(() => savedVisit(location.state, userId));
  const [history, setHistory] = useState<Answered[]>(saved.history);
  const [again, setAgain] = useState<number | undefined>(saved.again);
  // Read once, then cleared from the history entry: back to it again later (say from Browse),
  // an answer undone since must not be offered again. A reload of Rate starts a new visit.
  const restored = (location.state as { rateVisit?: unknown } | null)?.rateVisit !== undefined;
  useEffect(() => {
    if (restored) navigate(".", { replace: true, state: null });
  }, [restored, navigate]);
  // One answer or undo at a time, so the history stays in step with what was saved.
  const [saving, setSaving] = useState(false);
  const [undoFailed, setUndoFailed] = useState(false);
  // A movie shown again by Undo, unless it was answered on its page meanwhile.
  const tmdbId = again !== undefined && !answered.has(again) ? again : next.tmdbId;
  const { failed, finished, retry } = next;
  const last = history.at(-1);

  function onOpenMovie(event: MouseEvent<HTMLAnchorElement>) {
    // A new tab or window: this page stays, so there is nothing to save.
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    // An answer or undo still saving would be missing from the saved visit: it is a moment.
    if (saving) {
      event.preventDefault();
      return;
    }
    // Saved in this entry of the history, which the movie page's "Back to rating" returns to.
    const rateVisit = { userId, history, again };
    navigate(".", { replace: true, state: { rateVisit } });
  }

  function onAnswered(answer: Answered) {
    setHistory((done) => [...done, answer]);
    setAgain(undefined);
    setUndoFailed(false);
    setAnsweredHere(true);
  }

  async function undo() {
    if (!last || saving) return;
    setSaving(true);
    setUndoFailed(false);
    try {
      if (last.kind === "rating") await removeRating(last.tmdbId);
      else if (last.kind === "notSeen") await removeNotSeen(last.tmdbId);
      else await setWatchlist(last.tmdbId, false);
      setHistory((done) => done.filter((answer) => answer !== last));
      setAgain(last.tmdbId);
      setAnsweredHere(true);
    } catch {
      setUndoFailed(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      {last && (
        <div className="rate-undo">
          <button
            type="button"
            className="link-button"
            aria-label={`Undo your answer for ${last.title}`}
            aria-disabled={saving}
            onClick={undo}
          >
            ↶ Undo
          </button>
          {undoFailed && <span role="alert">That was not undone. Try again.</span>}
        </div>
      )}
      {tmdbId !== undefined && (
        <RateCard
          key={tmdbId}
          tmdbId={tmdbId}
          focus={answeredHere}
          saving={saving}
          setSaving={setSaving}
          onAnswered={onAnswered}
          onOpenMovie={onOpenMovie}
        />
      )}
      {tmdbId === undefined && failed && (
        <>
          <p role="alert">The next movie could not be loaded.</p>
          <button type="button" className="button" onClick={retry}>
            Try again
          </button>
        </>
      )}
      {tmdbId === undefined && !failed && (
        <p role="status">
          {finished ? "You have answered every movie in the catalog." : "Loading…"}
        </p>
      )}
      <Progress rated={answers.ratings.length} />
    </>
  );
}

/**
 * The next movie to ask about. The recommender picks it from everything answered so far, so the
 * list is asked for again after each answer. If the recommender cannot answer, the most popular
 * movies not answered yet are used instead, so rating still works.
 */
function useNextMovie(userId: number, answered: Set<number>) {
  const count = answered.size;
  const [picked, setPicked] = useState<{ forCount: number; ids: number[] }>();
  const [fallback, setFallback] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const popular = usePopularMovie(answered, fallback);

  useEffect(() => {
    if (fallback) return;
    const controller = new AbortController();
    getJson<ToRateList>(`${RECOMMENDER}/${userId}/to-rate?limit=5`, controller.signal).then(
      (result) => setPicked({ forCount: count, ids: result.items.map((item) => item.tmdb_id) }),
      () => !controller.signal.aborted && setFallback(true),
    );
    return () => controller.abort();
  }, [userId, count, fallback, attempt]);

  if (fallback) return popular;
  // A list asked for before the last answer is not used: the next one adapts to it.
  const current = picked?.forCount === count ? picked : undefined;
  const tmdbId = current?.ids.find((id) => !answered.has(id));
  return {
    tmdbId,
    failed: false,
    finished: current !== undefined && tmdbId === undefined,
    retry: () => setAttempt((n) => n + 1),
  };
}

/** Pages through the most popular movies and returns the first one not answered yet. */
function usePopularMovie(answered: Set<number>, enabled: boolean) {
  const [movies, setMovies] = useState<MovieSummary[]>([]);
  const [pages, setPages] = useState({ loaded: 0, total: Infinity });
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const movie = movies.find((m) => !answered.has(m.tmdb_id));
  const hasMore = pages.loaded * PAGE_SIZE < pages.total;
  const needMore = enabled && !movie && hasMore && !failed;

  useEffect(() => {
    if (!needMore) return;
    const controller = new AbortController();
    const page = pages.loaded + 1;
    const params = new URLSearchParams({
      sort: "popular",
      page: String(page),
      page_size: String(PAGE_SIZE),
    });
    getJson<MoviePageResult>(`/api/catalog/movies?${params}`, controller.signal).then(
      (result) => {
        setMovies((shown) => [...shown, ...result.items]);
        setPages({ loaded: page, total: result.total });
      },
      () => !controller.signal.aborted && setFailed(true),
    );
    return () => controller.abort();
  }, [needMore, pages.loaded, attempt]);

  return {
    tmdbId: movie?.tmdb_id,
    failed,
    finished: !movie && !hasMore,
    retry: () => {
      setFailed(false);
      setAttempt((n) => n + 1);
    },
  };
}

type CardProps = {
  focus: boolean;
  /** Shared with Undo: true while an answer or an undo is being saved. */
  saving: boolean;
  setSaving: (saving: boolean) => void;
  onAnswered: (answer: Answered) => void;
  /** Called as a link to the movie's page is clicked, before it is followed. */
  onOpenMovie: (event: MouseEvent<HTMLAnchorElement>) => void;
};

function RateCard({ tmdbId, ...props }: CardProps & { tmdbId: number }) {
  const { data: movie, error, retry } = useApi<MovieDetail>(`/api/catalog/movies/${tmdbId}`);
  if (error) {
    return (
      <>
        <p role="alert">The next movie could not be loaded.</p>
        <button type="button" className="button" onClick={retry}>
          Try again
        </button>
      </>
    );
  }
  if (!movie) return <p role="status">Loading…</p>;
  return <RateCardShown movie={movie} {...props} />;
}

function RateCardShown({
  movie,
  focus,
  saving,
  setSaving,
  onAnswered,
  onOpenMovie,
}: CardProps & { movie: MovieDetail }) {
  const { rate, answerNotSeen, setWatchlist } = useAccount();
  const [failed, setFailed] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);

  // After an answer: the next movie starts at the top (on a phone the buttons are at the
  // bottom), and the keyboard continues at its title.
  useLayoutEffect(() => {
    if (!focus) return;
    window.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [focus]);

  async function answer(kind: Answered["kind"], action: () => Promise<void>) {
    if (saving) return;
    setSaving(true);
    setFailed(false);
    try {
      await action();
      // This card goes away: the answers now include the movie.
      onAnswered({ tmdbId: movie.tmdb_id, title: movie.title, kind });
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }

  const id = movie.tmdb_id;
  // The movie page, to read more before answering; its "Back to rating" returns here.
  const toMovie = { to: `/movies/${id}`, state: { from: "rate" }, onClick: onOpenMovie };
  const facts = [
    movie.year,
    movie.runtime && runtime(movie.runtime),
    movie.director && `directed by ${movie.director}`,
  ];
  return (
    <article className="movie rate-card">
      {/* Poster, title and "More about it" are one link. Only the last is a Tab stop, so the
          keyboard reaches the stars quickly; the poster is hidden from screen readers. */}
      <Link {...toMovie} className="rate-poster" tabIndex={-1} aria-hidden="true">
        <Poster title={movie.title} path={movie.poster_path} size="w500" />
      </Link>
      <div className="movie-text">
        <div>
          <h2 className="movie-title" ref={heading} tabIndex={-1}>
            <Link {...toMovie} className="rate-title-link" tabIndex={-1}>
              {movie.title}
            </Link>
          </h2>
          <p className="quiet">{facts.filter(Boolean).join(", ") || MISSING}</p>
          <Link {...toMovie} className="rate-more">
            {/* Read as "More about it: <title>", starting with the words on screen. */}
            More about it<span className="visually-hidden">: {movie.title}</span>{" "}
            <span aria-hidden="true">→</span>
          </Link>
        </div>
        {movie.overview && <p className="movie-overview">{movie.overview}</p>}
        {/* On a phone, a bar fixed to the bottom of the screen (CSS). */}
        <div className="rate-actions">
          <div>
            <p className="rate-question">Seen it? Rate it.</p>
            <Stars size="large" busy={saving} onChange={(n) => answer("rating", () => rate(id, n))} />
          </div>
          <div className="movie-actions-row">
            <button
              type="button"
              className="button"
              aria-disabled={saving}
              onClick={() => answer("notSeen", () => answerNotSeen(id))}
            >
              Haven't seen it
            </button>
            <button
              type="button"
              className="button"
              aria-disabled={saving}
              onClick={() => answer("watchlist", () => setWatchlist(id, true))}
            >
              Add to watchlist
            </button>
          </div>
          <p className="quiet rate-hint">
            Haven't seen: skip it. Watchlist: skip it and save it for later.
          </p>
          {failed && <p role="alert">That was not saved. Try again.</p>}
        </div>
      </div>
    </article>
  );
}
