import { useEffect, useState } from "react";
import { Link } from "react-router";
import { ApiError, useApi } from "../api";
import { MovieCard } from "../movies/MovieCard";
import { Score } from "../movies/MoviePage";
import { MISSING, outOfTen, runtime } from "../movies/format";
import { Poster } from "../movies/Poster";
import type { MovieDetail, MoviePageResult, MovieSummary } from "../movies/types";
import { MatchTicket } from "../recommendations/Match";
import { METHODS, methodQuery, useMatchMethod } from "../recommendations/method";
import { WhyYoullLikeIt } from "../recommendations/WhyYoullLikeIt";
import {
  RECOMMENDER,
  type Match,
  type Method,
  type RecommendationList,
} from "../recommendations/types";
import { usePageTitle } from "../usePageTitle";
import { useAccount } from "./AccountProvider";
import { Progress } from "./Progress";
import { SignInPrompt } from "./SignInPrompt";
import { RATINGS_FOR_A_LIST } from "./types";

const LIST_SIZE = 50;

/** Under 10 ratings, how far the user is towards a list; then the list, best match first. */
export function ForYouPage() {
  usePageTitle("For you");
  const { user, answers } = useAccount();
  return (
    <>
      <h1>For you</h1>
      <SignInPrompt why="Rate movies you have seen, and MoviePilot learns what you like." />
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
      {user && answers && answers.ratings.length >= RATINGS_FOR_A_LIST && (
        <ForYouLists userId={user.id} ratingCount={answers.ratings.length} />
      )}
    </>
  );
}

/** The toggle between methods, and the list of the one picked. */
function ForYouLists({ userId, ratingCount }: { userId: number; ratingCount: number }) {
  const [method, setMethod] = useMatchMethod();
  // Without the v2 model, "People like you" gets the "predicted" list: that button is hidden.
  const [served, setServed] = useState<Method>();
  const shown = method === "collaborative" && served === "predicted" ? "predicted" : method;
  const options = METHODS.filter((m) => m.value !== "collaborative" || served !== "predicted");
  return (
    <>
      <div className="chips" role="group" aria-label="Match by">
        {options.map(({ value, label }) => (
          <button
            key={value}
            type="button"
            className="chip"
            aria-pressed={value === shown}
            onClick={() => setMethod(value)}
          >
            {label}
          </button>
        ))}
      </div>
      <p className="quiet method-about">{METHODS.find((m) => m.value === shown)?.about}</p>
      {/* A new rating or another method gives a new list. */}
      <ForYouList
        key={`${ratingCount}-${method}`}
        userId={userId}
        method={method}
        onServed={method === "collaborative" ? setServed : undefined}
      />
    </>
  );
}

function ForYouList({
  userId,
  method,
  onServed,
}: {
  userId: number;
  method: Method;
  onServed?: (method: Method) => void;
}) {
  const { answers } = useAccount();
  const query = methodQuery(method);
  const list = useApi<RecommendationList>(
    `${RECOMMENDER}/${userId}?limit=${LIST_SIZE}${query ? `&${query}` : ""}`,
  );
  const servedMethod = list.data?.method;
  useEffect(() => {
    if (servedMethod) onServed?.(servedMethod);
  }, [servedMethod, onServed]);
  // The list leaves out rated movies; this also covers a rating made since it was computed.
  const rated = new Set(answers?.ratings.map((r) => r.tmdb_id));
  const items = list.data?.items.filter((item) => !rated.has(item.tmdb_id)) ?? [];
  const ids = items.map((item) => item.tmdb_id);
  const movies = useApi<MoviePageResult>(
    ids.length
      ? `/api/catalog/movies?${new URLSearchParams([
          ["page_size", String(LIST_SIZE)],
          ...ids.map((id) => ["ids", String(id)]),
        ])}`
      : null,
  );

  if (list.error) return <ListProblem error={list.error} retry={list.retry} />;
  if (list.data && items.length === 0) {
    return <p>You have rated every movie we could suggest. Impressive.</p>;
  }
  if (movies.error) return <ListProblem error={movies.error} retry={movies.retry} />;
  if (!movies.data) return <p role="status">Loading your list…</p>;

  const byId = new Map(movies.data.items.map((m) => [m.tmdb_id, m]));
  // Movies no longer in the catalog are left out.
  const shown = items.flatMap((item) => {
    const movie = byId.get(item.tmdb_id);
    return movie ? [{ movie, match: item }] : [];
  });
  const [top, ...rest] = shown;
  return (
    <>
      {top && <TopPick movie={top.movie} match={top.match} />}
      <h2 className="visually-hidden">More for you</h2>
      <ul className="movie-grid for-you-grid">
        {rest.map(({ movie, match }) => (
          <li key={movie.tmdb_id}>
            <MovieCard movie={movie} match={match.match_pct} />
          </li>
        ))}
      </ul>
    </>
  );
}

function ListProblem({ error, retry }: { error: unknown; retry: () => void }) {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 409) {
    // The last recompute did not reach the recommender; the next rating sends them all again.
    return (
      <p>
        Your list is not ready yet. <Link to="/rate">Rate another movie</Link> to update it.
      </p>
    );
  }
  return (
    <div className="list-end">
      <p role="alert">
        {status === 503 ? "Recommendations are not ready yet." : "Your list could not be loaded."}
      </p>
      <button type="button" className="button" onClick={retry}>
        Try again
      </button>
    </div>
  );
}

/** The best match, large: ticket, title, facts, scores and Want to watch. */
function TopPick({ movie, match }: { movie: MovieSummary; match: Match }) {
  const { answers, setWatchlist } = useAccount();
  const { data: detail } = useApi<MovieDetail>(`/api/catalog/movies/${movie.tmdb_id}`);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const onWatchlist = answers?.watchlist.includes(movie.tmdb_id) ?? false;
  const facts = [
    movie.year,
    detail?.runtime && runtime(detail.runtime),
    detail?.director && `directed by ${detail.director}`,
  ];

  async function toggle() {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    try {
      await setWatchlist(movie.tmdb_id, !onWatchlist);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="top-pick" aria-labelledby="top-pick-title">
      <Poster title={movie.title} path={movie.poster_path} size="w342" />
      <div className="top-pick-text">
        <div className="top-pick-head">
          <MatchTicket pct={match.match_pct} size="medium" />
          <div>
            <h2 id="top-pick-title" className="top-pick-title">
              {movie.title}
            </h2>
            <p className="quiet">{facts.filter(Boolean).join(", ") || MISSING}</p>
          </div>
        </div>
        {detail?.overview && <p className="top-pick-overview">{detail.overview}</p>}
        <WhyYoullLikeIt tmdbId={movie.tmdb_id} level="h3" />
        <dl className="scores">
          <Score name="IMDb" value={outOfTen(movie.imdb_rating)} />
          <Score name="Metacritic" value={detail?.metacritic?.toString() ?? MISSING} />
        </dl>
        <div className="movie-actions-row">
          <button
            type="button"
            className="button"
            aria-pressed={onWatchlist}
            aria-disabled={busy}
            onClick={toggle}
          >
            Want to watch
          </button>
          <Link to={`/movies/${movie.tmdb_id}`} className="button button-link">
            Open movie
          </Link>
        </div>
        {failed && <p role="alert">That was not saved. Try again.</p>}
      </div>
    </article>
  );
}
