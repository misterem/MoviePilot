import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import type { MovieDetail } from "./types";

const ARRIVAL: MovieDetail = {
  tmdb_id: 329865,
  title: "Arrival",
  year: 2016,
  poster_path: "/arrival.jpg",
  imdb_rating: 7.9,
  imdb_id: "tt2543164",
  runtime: 116,
  genres: ["Drama", "Science Fiction"],
  director: "Denis Villeneuve",
  cast: ["Amy Adams"],
  overview: "A linguist meets silent ships.",
  tmdb_score: 7.6,
  metacritic: 81,
  original_language: "en",
  spoken_languages: ["en"],
  imdb_languages: [],
};
const BARE: MovieDetail = {
  ...ARRIVAL,
  tmdb_id: 2,
  title: "Obscure",
  year: null,
  poster_path: null,
  imdb_rating: null,
  runtime: null,
  genres: [],
  director: null,
  cast: [],
  overview: null,
  tmdb_score: null,
  metacritic: null,
  original_language: null,
  spoken_languages: [],
  imdb_languages: [],
};

let requests: URL[];
let answers: Record<string, (url: URL) => unknown>;

beforeEach(() => {
  requests = [];
  answers = {
    "/api/catalog/genres": () => ["Drama", "Science Fiction"],
    "/api/catalog/movies": () => ({ items: [ARRIVAL, BARE], total: 2 }),
    "/api/catalog/movies/329865": () => ARRIVAL,
    "/api/catalog/movies/2": () => BARE,
    "/api/catalog/movies/101": () => ({
      ...ARRIVAL,
      tmdb_id: 101,
      title: "Léon: The Professional",
      original_language: "fr",
      spoken_languages: ["en", "fr", "it"],
    }),
    "/api/catalog/movies/496243": () => ({
      ...ARRIVAL,
      tmdb_id: 496243,
      title: "Parasite",
      original_language: "ko",
      spoken_languages: ["en", "de", "ko"],
      imdb_languages: ["Korean", "English"],
    }),
  };
  vi.stubGlobal("scrollTo", () => {});
  // An answer that is a number is an error status; a missing one is a 404.
  vi.stubGlobal("fetch", (path: string) => {
    const url = new URL(path, "http://localhost");
    requests.push(url);
    const answer = answers[url.pathname]?.(url) ?? 404;
    if (typeof answer === "number") return Promise.resolve(new Response(null, { status: answer }));
    return Promise.resolve(Response.json(answer));
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

function lastSearch() {
  const search = requests.findLast((url) => url.pathname === "/api/catalog/movies");
  return Object.fromEntries(search!.searchParams);
}

test("browse shows movies, and a missing score as a dash", async () => {
  renderAt("/browse");
  const arrival = await screen.findByRole("link", { name: /Arrival/ });
  expect(within(arrival).getByText("IMDb 7.9")).toBeTruthy();
  const bare = screen.getByRole("link", { name: /Obscure/ });
  expect(within(bare).getByText("not available")).toBeTruthy();
});

test("search, genre and sort are sent to the catalog", async () => {
  renderAt("/browse");
  fireEvent.click(await screen.findByRole("button", { name: "Drama" }));
  fireEvent.change(screen.getByLabelText("Sort by"), { target: { value: "imdb" } });
  fireEvent.change(screen.getByLabelText("Search by title"), { target: { value: "arr" } });
  await vi.waitFor(() =>
    expect(lastSearch()).toEqual({ query: "arr", genre: "Drama", sort: "imdb", page: "1", page_size: "24" }),
  );
});

test("a search in the URL is applied", async () => {
  renderAt("/browse?query=heat&genre=Drama&sort=bogus");
  await screen.findByRole("link", { name: /Arrival/ });
  expect(lastSearch()).toEqual({ query: "heat", genre: "Drama", sort: "popular", page: "1", page_size: "24" });
  expect(screen.getByLabelText<HTMLInputElement>("Search by title").value).toBe("heat");
});

test("show more adds the next page", async () => {
  answers["/api/catalog/movies"] = (url) => ({
    items: [url.searchParams.get("page") === "1" ? ARRIVAL : BARE],
    total: 25,
  });
  renderAt("/browse");
  const more = await screen.findByRole("button", { name: "Show more" });
  more.focus();
  fireEvent.click(more);
  expect(document.activeElement).toBe(more);
  const added = await screen.findByRole("link", { name: /Obscure/ });
  expect(document.activeElement).toBe(added);
  expect(screen.getByRole("link", { name: /Arrival/ })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
});

test("a movie that appears on two pages is shown once", async () => {
  answers["/api/catalog/movies"] = (url) => ({
    items: url.searchParams.get("page") === "1" ? [ARRIVAL] : [ARRIVAL, BARE],
    total: 25,
  });
  renderAt("/browse");
  fireEvent.click(await screen.findByRole("button", { name: "Show more" }));
  expect(await screen.findByRole("link", { name: /Obscure/ })).toBeTruthy();
  expect(screen.getAllByRole("link", { name: /Arrival/ })).toHaveLength(1);
});

test("an empty search says so", async () => {
  answers["/api/catalog/movies"] = () => ({ items: [], total: 0 });
  renderAt("/browse?query=zzz");
  expect(await screen.findByText(/No movies found/)).toBeTruthy();
});

test("when the catalog is down, browse offers to try again", async () => {
  const movies = answers["/api/catalog/movies"];
  answers = { "/api/catalog/movies": () => 503 };
  renderAt("/browse");
  const retry = await screen.findByRole("button", { name: "Try again" });
  answers["/api/catalog/movies"] = movies;
  retry.focus();
  fireEvent.click(retry);
  const first = await screen.findByRole("link", { name: /Arrival/ });
  expect(document.activeElement).toBe(first);
});

test("the movie page shows details and scores", async () => {
  renderAt("/movies/329865");
  expect(await screen.findByRole("heading", { name: "Arrival" })).toBeTruthy();
  for (const text of ["2016, 1 h 56 min, Drama, Science Fiction", "7.9", "81", "7.6"]) {
    expect(screen.getByText(text)).toBeTruthy();
  }
  expect(screen.getByText("Denis Villeneuve")).toBeTruthy();
  expect(screen.getByText("Language").nextElementSibling?.textContent).toBe("English");
  await vi.waitFor(() => expect(document.title).toBe("Arrival | MoviePilot"));
});

test("the movie page works with everything missing", async () => {
  renderAt("/movies/2");
  expect(await screen.findByRole("heading", { name: "Obscure" })).toBeTruthy();
  expect(screen.getAllByText("—")).toHaveLength(3);
  expect(screen.getByText("No description yet.")).toBeTruthy();
  expect(screen.queryByText("Director")).toBeNull();
  expect(screen.queryByText(/^Language/)).toBeNull();
});

test("the movie page lists IMDb's languages, main one first, when it has them", async () => {
  renderAt("/movies/496243");
  expect(await screen.findByRole("heading", { name: "Parasite" })).toBeTruthy();
  expect(screen.getByText("Languages").nextElementSibling?.textContent).toBe("Korean, English");
});

test("the movie page lists every spoken language, not the original one", async () => {
  renderAt("/movies/101");
  expect(await screen.findByRole("heading", { name: "Léon: The Professional" })).toBeTruthy();
  expect(screen.getByText("Languages").nextElementSibling?.textContent).toBe(
    "English, French, Italian",
  );
  expect(screen.queryByText("Language")).toBeNull();
});

test("the IMDb score links to the movie on IMDb, in a new tab", async () => {
  renderAt("/movies/329865");
  const link = await screen.findByRole("link", { name: "IMDb (opens in a new tab)" });
  expect(link.getAttribute("href")).toBe("https://www.imdb.com/title/tt2543164/");
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
});

test("without a rating the IMDb link is still there; without an IMDb id there is none", async () => {
  renderAt("/movies/2");
  expect(await screen.findByRole("link", { name: /^IMDb/ })).toBeTruthy();
  cleanup();
  answers["/api/catalog/movies/2"] = () => ({ ...BARE, imdb_id: null });
  renderAt("/movies/2");
  expect(await screen.findByRole("heading", { name: "Obscure" })).toBeTruthy();
  expect(screen.queryByRole("link", { name: /^IMDb/ })).toBeNull();
  expect(screen.getByText("IMDb")).toBeTruthy();
});

test("a poster that does not load is replaced by the title", async () => {
  renderAt("/browse");
  const arrival = await screen.findByRole("link", { name: /Arrival/ });
  fireEvent.error(arrival.querySelector("img")!);
  expect(arrival.querySelector(".poster-missing")?.textContent).toBe("Arrival");
});

test("after trying again, the movie page continues at the title", async () => {
  answers["/api/catalog/movies/329865"] = () => 503;
  renderAt("/movies/329865");
  const retry = await screen.findByRole("button", { name: "Try again" });
  answers["/api/catalog/movies/329865"] = () => ARRIVAL;
  retry.focus();
  fireEvent.click(retry);
  expect(document.activeElement).toBe(retry);
  const title = await screen.findByRole("heading", { name: "Arrival" });
  expect(document.activeElement).toBe(title);
});

test("an id that is not a number is never requested", () => {
  renderAt("/movies/..%2Fgenres");
  expect(screen.getByRole("heading", { name: "Movie not found" })).toBeTruthy();
  expect(document.title).toBe("Movie not found | MoviePilot");
  expect(requests.filter((url) => url.pathname.startsWith("/api/catalog"))).toEqual([]);
});

test.each([
  ["/movies/999", "Movie not found"],
  ["/movies/2", "The movie could not be loaded."],
])("%s shows an error when it has none", async (path, message) => {
  answers["/api/catalog/movies/2"] = () => 503;
  renderAt(path);
  expect(await screen.findByText(message)).toBeTruthy();
});
