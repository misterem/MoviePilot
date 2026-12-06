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
          {movies.failed && <p role="alert">Some movies could not be loaded.</p>}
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
function useMovies(ids: number[]) {
  const [byId, setById] = useState(new Map<number, MovieSummary>());
  const [failed, setFailed] = useState(false);
  const missing = ids.filter((id) => !byId.has(id)).sort((a, b) => a - b);
  const key = missing.join(",");

  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    const wanted = key.split(",");
    const requests = [];
    for (let start = 0; start < wanted.length; start += IDS_PER_REQUEST) {
      const params = new URLSearchParams({ page_size: String(IDS_PER_REQUEST) });
      for (const id of wanted.slice(start, start + IDS_PER_REQUEST)) params.append("ids", id);
      requests.push(getJson<MoviePageResult>(`/api/catalog/movies?${params}`, controller.signal));
    }
    Promise.all(requests).then(
      (pages) => {
        setById((known) => {
          const next = new Map(known);
          for (const movie of pages.flatMap((page) => page.items)) next.set(movie.tmdb_id, movie);
          return next;
        });
        setFailed(false);
      },
      () => !controller.signal.aborted && setFailed(true),
    );
    return () => controller.abort();
  }, [key]);

  return { byId, failed };
}
