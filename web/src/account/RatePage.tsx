import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { getJson, useApi } from "../api";
import { MISSING, runtime } from "../movies/format";
import { Poster } from "../movies/Poster";
import type { MovieDetail, MoviePageResult, MovieSummary } from "../movies/types";
import { usePageTitle } from "../usePageTitle";
import { useAccount } from "./AccountProvider";
import { Progress } from "./Progress";
import { SignInPrompt } from "./SignInPrompt";
import { Stars } from "./Stars";
import type { Answers } from "./types";

const PAGE_SIZE = 50;

/**
 * One movie at a time: rate it, say you have not seen it, or save it for later.
 * Until the recommender chooses (feature 4), the movies are the most popular ones not yet answered.
 */
export function RatePage() {
  usePageTitle("Rate");
  const { answers } = useAccount();
  return (
    <>
      <h1 className={answers ? "visually-hidden" : undefined}>Rate movies</h1>
      <SignInPrompt why="Sign in to rate movies and build your list." />
      {answers && <RateFeed answers={answers} />}
    </>
  );
}

function RateFeed({ answers }: { answers: Answers }) {
  const answered = new Set([
    ...answers.ratings.map((r) => r.tmdb_id),
    ...answers.notSeen,
    ...answers.watchlist,
  ]);
  const { movie, failed, finished, retry } = useNextMovie(answered);
  // After the first answer, the keyboard continues at the next movie's title.
  const [answeredHere, setAnsweredHere] = useState(false);

  return (
    <>
      {movie && (
        <RateCard
          key={movie.tmdb_id}
          movie={movie}
          focus={answeredHere}
          onAnswered={() => setAnsweredHere(true)}
        />
      )}
      {!movie && failed && (
        <>
          <p role="alert">The next movie could not be loaded.</p>
          <button type="button" className="button" onClick={retry}>
            Try again
          </button>
        </>
      )}
      {!movie && !failed && (
        <p role="status">
          {finished ? "You have answered every movie in the catalog." : "Loading…"}
        </p>
      )}
      <Progress rated={answers.ratings.length} />
    </>
  );
}

/** Pages through the most popular movies and returns the first one not answered yet. */
function useNextMovie(answered: Set<number>) {
  const [movies, setMovies] = useState<MovieSummary[]>([]);
  const [pages, setPages] = useState({ loaded: 0, total: Infinity });
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const movie = movies.find((m) => !answered.has(m.tmdb_id));
  const hasMore = pages.loaded * PAGE_SIZE < pages.total;
  const needMore = !movie && hasMore && !failed;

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
    movie,
    failed,
    finished: !movie && !hasMore,
    retry: () => {
      setFailed(false);
      setAttempt((n) => n + 1);
    },
  };
}

function RateCard({
  movie,
  focus,
  onAnswered,
}: {
  movie: MovieSummary;
  focus: boolean;
  onAnswered: () => void;
}) {
  const { rate, answerNotSeen, setWatchlist } = useAccount();
  // Details add the runtime, director and overview; without them the card still works.
  const { data: detail } = useApi<MovieDetail>(`/api/catalog/movies/${movie.tmdb_id}`);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);

  useLayoutEffect(() => {
    if (focus) heading.current?.focus();
  }, [focus]);

  async function answer(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    try {
      await action();
      onAnswered(); // This card goes away: the answers now include the movie.
    } catch {
      setFailed(true);
      setBusy(false);
    }
  }

  const id = movie.tmdb_id;
  const facts = [
    movie.year,
    detail?.runtime && runtime(detail.runtime),
    detail?.director && `directed by ${detail.director}`,
  ];
  return (
    <article className="movie rate-card">
      <Poster title={movie.title} path={movie.poster_path} size="w500" />
      <div className="movie-text">
        <div>
          <h2 className="movie-title" ref={heading} tabIndex={-1}>
            {movie.title}
          </h2>
          <p className="quiet">{facts.filter(Boolean).join(", ") || MISSING}</p>
        </div>
        {detail?.overview && <p className="movie-overview">{detail.overview}</p>}
        <div>
          <p className="rate-question">Seen it? Rate it.</p>
          <Stars size="large" busy={busy} onChange={(n) => answer(() => rate(id, n))} />
        </div>
        <div className="movie-actions-row">
          <button
            type="button"
            className="button"
            aria-disabled={busy}
            onClick={() => answer(() => answerNotSeen(id))}
          >
            Haven't seen it
          </button>
          <button
            type="button"
            className="button"
            aria-disabled={busy}
            onClick={() => answer(() => setWatchlist(id, true))}
          >
            Want to watch
          </button>
        </div>
        {failed && <p role="alert">That was not saved. Try again.</p>}
      </div>
    </article>
  );
}
