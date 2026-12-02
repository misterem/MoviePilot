import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { getJson } from "../api";
import { outOfTen } from "./format";
import { Poster } from "./Poster";
import { Value } from "./Value";
import type { MoviePageResult, MovieSummary } from "./types";

const PAGE_SIZE = 24;

/** Loads page after page for one search. Give it a `key` so a new search starts over. */
export function MovieList({ search }: { search: string }) {
  const [movies, setMovies] = useState<MovieSummary[]>([]);
  const [pagesShown, setPagesShown] = useState(0);
  const [total, setTotal] = useState<number>();
  const [request, setRequest] = useState({ page: 1 });
  const [status, setStatus] = useState<"loading" | "ready" | "failed">("loading");

  // Stays true while a retry is loading, so the button keeps its place.
  const [failed, setFailed] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  // Where a keyboard user continues: the first movie the button added.
  const [focusIndex, setFocusIndex] = useState<number>();

  // A layout effect, so the focus moves in the same step as the movies appear.
  useLayoutEffect(() => {
    if (focusIndex === undefined) return;
    list.current?.querySelectorAll("a")[focusIndex]?.focus({ preventScroll: true });
  }, [focusIndex]);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams(search);
    params.set("page", String(request.page));
    params.set("page_size", String(PAGE_SIZE));
    getJson<MoviePageResult>(`/api/catalog/movies?${params}`, controller.signal).then(
      (result) => {
        if (button.current && button.current === document.activeElement) {
          setFocusIndex(list.current?.children.length ?? 0);
        }
        // Pages can overlap if scores change in between.
        setMovies((shown) => {
          const ids = new Set(shown.map((movie) => movie.tmdb_id));
          return [...shown, ...result.items.filter((movie) => !ids.has(movie.tmdb_id))];
        });
        setPagesShown(request.page);
        setTotal(result.total);
        setFailed(false);
        setStatus("ready");
      },
      () => {
        if (controller.signal.aborted) return;
        setStatus("failed");
        setFailed(true);
      },
    );
    return () => controller.abort();
  }, [search, request]);

  const hasButton = failed || (total !== undefined && pagesShown * PAGE_SIZE < total);

  function load(page: number) {
    setStatus("loading");
    setRequest({ page });
  }

  return (
    <>
      <p className="quiet" role="status">
        {status === "loading" && "Loading movies…"}
        {status === "ready" && countText(total ?? 0)}
      </p>
      <ul className="movie-grid" ref={list}>
        {movies.map((movie) => (
          <li key={movie.tmdb_id}>
            <Link to={`/movies/${movie.tmdb_id}`} className="movie-card">
              <Poster title={movie.title} path={movie.poster_path} size="w342" />
              <span className="movie-card-title">{movie.title}</span>
              <span className="movie-card-facts">
                <span>{movie.year}</span>
                <span>
                  IMDb <Value text={outOfTen(movie.imdb_rating)} />
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <div className="list-end">
        {status === "failed" && <p role="alert">The movies could not be loaded.</p>}
        {/* One button that stays while loading, so the keyboard focus is not lost. */}
        {hasButton && (
          <button
            ref={button}
            className="button"
            aria-disabled={status === "loading"}
            onClick={() => status !== "loading" && load(failed ? request.page : request.page + 1)}
          >
            {failed ? "Try again" : "Show more"}
          </button>
        )}
      </div>
    </>
  );
}

function countText(total: number): string {
  if (total === 0) return "No movies found. Try another title, or choose All.";
  return `${total.toLocaleString("en")} ${total === 1 ? "movie" : "movies"}`;
}
