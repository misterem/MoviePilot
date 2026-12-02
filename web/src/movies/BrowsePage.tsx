import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { useApi } from "../api";
import { usePageTitle } from "../usePageTitle";
import { MovieList } from "./MovieList";

const SORTS = [
  { value: "popular", label: "Most popular" },
  { value: "newest", label: "Newest" },
  { value: "imdb", label: "IMDb score" },
];
const TYPING_PAUSE_MS = 250;

/** The search lives in the URL, so it can be shared and survives a reload. */
export function BrowsePage() {
  usePageTitle("Browse");
  const [params, setParams] = useSearchParams();
  const query = params.get("query") ?? "";
  const genre = params.get("genre") ?? "";
  const sort = SORTS.find(({ value }) => value === params.get("sort"))?.value ?? "popular";
  const genres = useApi<string[]>("/api/catalog/genres");
  const searchBox = useRef<HTMLInputElement>(null);

  const search = new URLSearchParams({ query, sort });
  if (genre) search.set("genre", genre);
  const settledSearch = useSettled(search.toString());

  // The box keeps its own text while someone types in it; otherwise it follows the URL.
  useEffect(() => {
    const box = searchBox.current;
    if (box && box !== document.activeElement) box.value = query;
  }, [query]);

  function change(name: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next, { replace: true });
  }

  return (
    <>
      <h1 className="visually-hidden">Browse</h1>
      <div className="search-row">
        <input
          ref={searchBox}
          type="search"
          className="field search-field"
          aria-label="Search by title"
          placeholder="Search by title"
          maxLength={100}
          defaultValue={query}
          onChange={(event) => change("query", event.target.value)}
        />
        <select
          className="field"
          aria-label="Sort by"
          value={sort}
          onChange={(event) => change("sort", event.target.value)}
        >
          {SORTS.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      {/* Without the genre list, search and sort still work. */}
      {genres.data && (
        <div className="chips" role="group" aria-label="Genre">
          {["", ...genres.data].map((name) => (
            <button
              key={name}
              className="chip"
              aria-pressed={name === genre}
              onClick={() => change("genre", name)}
            >
              {name || "All"}
            </button>
          ))}
        </div>
      )}
      <MovieList key={settledSearch} search={settledSearch} />
    </>
  );
}

/** The value once it has stopped changing, so typing does not send a request per letter. */
function useSettled(value: string): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), TYPING_PAUSE_MS);
    return () => clearTimeout(timer);
  }, [value]);
  return settled;
}
