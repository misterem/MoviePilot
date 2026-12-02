import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getJson } from "../api";
import { outOfTen } from "./format";
import { Poster } from "./Poster";
import type { MoviePageResult, MovieSummary } from "./types";

/** Loads page after page for one search. Give it a `key` so a new search starts over. */
export function MovieList({ search }: { search: string }) {
  const [movies, setMovies] = useState<MovieSummary[]>([]);
  const [total, setTotal] = useState<number>();
  const [request, setRequest] = useState({ page: 1 });
  const [status, setStatus] = useState<"loading" | "ready" | "failed">("loading");

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams(search);
    params.set("page", String(request.page));
    getJson<MoviePageResult>(`/api/catalog/movies?${params}`, controller.signal).then(
      (result) => {
        setMovies((shown) => [...shown, ...result.items]);
        setTotal(result.total);
        setStatus("ready");
      },
      () => {
        if (!controller.signal.aborted) setStatus("failed");
      },
    );
    return () => controller.abort();
  }, [search, request]);

  function load(page: number) {
    setStatus("loading");
    setRequest({ page });
  }

  return (
    <>
      <p className="quiet" role="status">
        {total === 0
          ? "No movies found. Try another title, or choose All."
          : total !== undefined && `${total.toLocaleString("en")} ${total === 1 ? "movie" : "movies"}`}
      </p>
      <ul className="movie-grid">
        {movies.map((movie) => (
          <li key={movie.tmdb_id}>
            <Link to={`/movies/${movie.tmdb_id}`} className="movie-card">
              <Poster title={movie.title} path={movie.poster_path} size="w342" />
              <span className="movie-card-title">{movie.title}</span>
              <span className="movie-card-facts">
                <span>{movie.year}</span>
                <span>IMDb {outOfTen(movie.imdb_rating)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <div className="list-end">
        {status === "loading" && <p className="quiet">Loading movies…</p>}
        {status === "failed" && (
          <div role="alert">
            <p>The movies could not be loaded.</p>
            <button className="button" onClick={() => load(request.page)}>
              Try again
            </button>
          </div>
        )}
        {status === "ready" && movies.length < (total ?? 0) && (
          <button className="button" onClick={() => load(request.page + 1)}>
            Show more
          </button>
        )}
      </div>
    </>
  );
}
