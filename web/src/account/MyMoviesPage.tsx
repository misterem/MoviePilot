import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getJson } from "../api";
import { MovieCard } from "../movies/MovieCard";
import type { MoviePageResult, MovieSummary } from "../movies/types";
import { usePageTitle } from "../usePageTitle";
import { useAccount } from "./AccountProvider";
import { SignInPrompt } from "./SignInPrompt";
import { StarsShown } from "./Stars";

/** Catalog answers at most 100 ids per request. */
const IDS_PER_REQUEST = 100;

/** The watchlist and the user's ratings, newest first. */
export function MyMoviesPage() {
  usePageTitle("My movies");
  const { answers } = useAccount();
  const ids = answers ? [...answers.watchlist, ...answers.ratings.map((r) => r.tmdb_id)] : [];
  const movies = useMovies(ids);

  return (
    <>
      <h1>My movies</h1>
      <SignInPrompt why="Sign in to see your watchlist and your ratings." />
      {answers && (
        <>
          {movies.failed && (
            <div className="list-end">
              <p role="alert">Your movies could not be loaded.</p>
              <button type="button" className="button" onClick={movies.retry}>
                Try again
              </button>
            </div>
          )}
          {movies.loading && <p role="status">Loading movies…</p>}
          {movies.absent > 0 && (
            <p className="quiet">
              {movies.absent === 1
                ? "1 movie is no longer in the catalog."
                : `${movies.absent} movies are no longer in the catalog.`}
            </p>
          )}
          <section className="my-section" aria-labelledby="my-watchlist">
            <h2 id="my-watchlist">Want to watch</h2>
            {answers.watchlist.length === 0 ? (
              <p className="quiet">Nothing yet. Press Want to watch on a movie to save it here.</p>
            ) : (
              <Grid ids={answers.watchlist} movies={movies.byId} />
            )}
          </section>
          <section className="my-section" aria-labelledby="my-ratings">
            <h2 id="my-ratings">Your ratings</h2>
            {answers.ratings.length === 0 ? (
              <p className="quiet">
                None yet. <Link to="/rate">Rate movies</Link>
              </p>
            ) : (
              <Grid
                ids={answers.ratings.map((r) => r.tmdb_id)}
                movies={movies.byId}
                note={(id) => (
                  <StarsShown stars={answers.ratings.find((r) => r.tmdb_id === id)!.stars} />
                )}
              />
            )}
          </section>
        </>
      )}
    </>
  );
}

function Grid({
  ids,
  movies,
  note,
}: {
  ids: number[];
  movies: Map<number, MovieSummary>;
  note?: (id: number) => React.ReactNode;
}) {
  // A movie that is not (or not yet) loaded is left out rather than shown empty.
  const shown = ids.flatMap((id) => movies.get(id) ?? []);
  return (
    <ul className="movie-grid">
      {shown.map((movie) => (
        <li key={movie.tmdb_id}>
          <MovieCard movie={movie} note={note?.(movie.tmdb_id)} />
        </li>
      ))}
    </ul>
  );
}

/** Loads the movies with these ids from catalog. Already loaded ones are not asked for again. */
function useMovies(allIds: number[]) {
  const ids = [...new Set(allIds)]; // A rated movie can be on the watchlist too.
  const [byId, setById] = useState(new Map<number, MovieSummary>());
  // Asked for, but catalog does not have them.
  const [absent, setAbsent] = useState(new Set<number>());
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const missing = ids.filter((id) => !byId.has(id) && !absent.has(id)).sort((a, b) => a - b);
  const key = missing.join(",");

  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    const wanted = key.split(",").map(Number);
    const requests = [];
    for (let start = 0; start < wanted.length; start += IDS_PER_REQUEST) {
      const params = new URLSearchParams({ page_size: String(IDS_PER_REQUEST) });
      for (const id of wanted.slice(start, start + IDS_PER_REQUEST))
        params.append("ids", String(id));
      requests.push(getJson<MoviePageResult>(`/api/catalog/movies?${params}`, controller.signal));
    }
    Promise.all(requests).then(
      (pages) => {
        const found = pages.flatMap((page) => page.items);
        const foundIds = new Set(found.map((movie) => movie.tmdb_id));
        setById((known) => new Map([...known, ...found.map((m) => [m.tmdb_id, m] as const)]));
        setAbsent((known) => new Set([...known, ...wanted.filter((id) => !foundIds.has(id))]));
        setFailed(false);
      },
      () => !controller.signal.aborted && setFailed(true),
    );
    return () => controller.abort();
  }, [key, attempt]);

  return {
    byId,
    failed,
    loading: missing.length > 0 && !failed,
    absent: ids.filter((id) => absent.has(id)).length,
    retry: () => {
      setFailed(false);
      setAttempt((n) => n + 1);
    },
  };
}
