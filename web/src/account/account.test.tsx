import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import type { MovieDetail, MovieSummary } from "../movies/types";
import type { MyMoviesResult } from "./types";

const UR = "/api/users-ratings";
const REC = "/api/recommender/recommendations/1";
const REC_LIST = `GET ${REC}`;
const DANA = { id: 1, name: "Dana", email: "dana@example.com" };

function movie(tmdb_id: number, title: string): MovieDetail {
  return {
    tmdb_id,
    title,
    year: 2016,
    poster_path: null,
    imdb_rating: 7.9,
    imdb_id: null,
    runtime: 116,
    genres: [],
    director: "Denis Villeneuve",
    cast: [],
    overview: `${title} overview.`,
    tmdb_score: null,
    metacritic: null,
    original_language: null,
    spoken_languages: [],
    imdb_languages: [],
  };
}

const MOVIES = [movie(1, "Arrival"), movie(2, "Her"), movie(3, "Moon")];

type Answer = unknown | number | ((url: URL, body: unknown) => unknown);
let requests: { method: string; path: string; search: string; body: unknown }[];
let answers: Record<string, Answer>;
let mine: MyMoviesResult;
let session: boolean;
let googleCallback: ((answer: { credential: string }) => void) | undefined;
let buttonOptions: Record<string, string | number> | undefined;

function summary({ tmdb_id, title, year, poster_path, imdb_rating }: MovieDetail): MovieSummary {
  return { tmdb_id, title, year, poster_path, imdb_rating };
}

beforeEach(() => {
  localStorage.clear();
  requests = [];
  mine = { ratings: [], watchlist: [], not_seen: [] };
  session = true;
  answers = {
    [`GET ${UR}/me`]: () => (session ? DANA : 401),
    [`GET ${UR}/me/movies`]: () => mine,
    [`GET ${UR}/auth/config`]: { google_client_id: "client-id" },
    [`POST ${UR}/auth/google`]: () => {
      session = true;
      return DANA;
    },
    [`POST ${UR}/auth/sign-out`]: () => {
      session = false;
      return 204;
    },
    "GET /api/catalog/movies": (url: URL) => {
      const ids = url.searchParams.getAll("ids").map(Number);
      const items = ids.length ? MOVIES.filter((m) => ids.includes(m.tmdb_id)) : MOVIES;
      return { items: items.map(summary), total: items.length };
    },
  };
  for (const m of MOVIES) answers[`GET /api/catalog/movies/${m.tmdb_id}`] = m;
  // The recommender asks about the movies in catalog order, as a stand-in for its own choice.
  answers[`GET ${REC}/to-rate`] = { items: MOVIES.map(({ tmdb_id }) => ({ tmdb_id })) };
  for (const kind of ["ratings", "watchlist", "not-seen"]) {
    for (const m of MOVIES) {
      answers[`PUT ${UR}/me/${kind}/${m.tmdb_id}`] = (_url: URL, body: unknown) =>
        kind === "ratings" ? { tmdb_id: m.tmdb_id, ...(body as object), updated_at: "" } : 204;
      answers[`DELETE ${UR}/me/${kind}/${m.tmdb_id}`] = 204;
    }
  }
  vi.stubGlobal("scrollTo", () => {});
  // A number is a status without a body; a missing answer is a 404.
  vi.stubGlobal("fetch", (path: string, init?: RequestInit) => {
    const url = new URL(path, "http://localhost");
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    requests.push({ method, path: url.pathname, search: url.search, body });
    let answer = answers[`${method} ${url.pathname}`] ?? 404;
    if (typeof answer === "function") answer = answer(url, body);
    if (answer instanceof Promise) return answer; // Never settles: still loading.
    if (typeof answer === "number") return Promise.resolve(new Response(null, { status: answer }));
    return Promise.resolve(Response.json(answer));
  });
  // Google's script: its button hands over a fake ID token when clicked.
  googleCallback = undefined;
  vi.stubGlobal("google", {
    accounts: {
      id: {
        initialize: (options: { callback: typeof googleCallback }) => {
          googleCallback = options.callback;
        },
        renderButton: (parent: HTMLElement, options: Record<string, string | number>) => {
          buttonOptions = options;
          const button = document.createElement("button");
          button.textContent = "Sign in with Google";
          button.onclick = () => googleCallback?.({ credential: "google-id-token" });
          parent.replaceChildren(button);
        },
        disableAutoSelect: () => {},
      },
    },
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderAt(path: string | { pathname: string; state: unknown }) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

function sent(method: string, path: string) {
  return requests.filter((r) => r.method === method && r.path === path);
}

function signedOut() {
  session = false;
}

test("signing in with Google sends the ID token and shows who is signed in", async () => {
  signedOut();
  renderAt("/");
  fireEvent.click(
    await screen.findAllByRole("button", { name: "Sign in with Google" }).then((b) => b[0]),
  );
  expect(await screen.findByRole("button", { name: "Account: Dana" })).toBeTruthy();
  expect(sent("POST", `${UR}/auth/google`)[0].body).toEqual({ credential: "google-id-token" });
  expect(await screen.findByText("0 of 10 rated")).toBeTruthy();
});

test("Google's button is in English, like the site, whatever the browser's language", async () => {
  signedOut();
  renderAt("/");
  await screen.findAllByRole("button", { name: "Sign in with Google" });
  expect(buttonOptions?.locale).toBe("en");
});

test("a failed sign-in says so", async () => {
  signedOut();
  answers[`POST ${UR}/auth/google`] = 401;
  renderAt("/browse");
  fireEvent.click(await screen.findByRole("button", { name: "Sign in with Google" }));
  expect(await screen.findByText("Sign-in failed. Try again.")).toBeTruthy();
});

test("without a Google client, sign-in is shown as unavailable", async () => {
  signedOut();
  answers[`GET ${UR}/auth/config`] = { google_client_id: null };
  renderAt("/browse");
  expect(await screen.findByText("Sign-in is unavailable")).toBeTruthy();
});

test("the account menu leads to my movies and closes on Escape or a click outside", async () => {
  renderAt("/browse");
  const account = await screen.findByRole("button", { name: "Account: Dana" });
  expect(account.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByRole("link", { name: /My movies/ })).toBeNull();

  fireEvent.click(account);
  expect(account.getAttribute("aria-expanded")).toBe("true");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("link", { name: /My movies/ })).toBeNull();
  expect(document.activeElement).toBe(account);

  fireEvent.click(account);
  fireEvent.pointerDown(screen.getByRole("main"));
  expect(screen.queryByRole("link", { name: /My movies/ })).toBeNull();

  fireEvent.click(account);
  const myMovies = screen.getByRole("link", { name: /My movies/ });
  expect(myMovies.textContent).toContain("Ratings and watchlist");
  fireEvent.click(myMovies);
  expect(await screen.findByRole("heading", { name: "My movies" })).toBeTruthy();
  expect(screen.queryByRole("link", { name: /My movies/ })).toBeNull();

  // Already on My movies: the link does not change the page, but still closes the menu.
  fireEvent.click(account);
  fireEvent.click(screen.getByRole("link", { name: /My movies/ }));
  expect(account.getAttribute("aria-expanded")).toBe("false");
});

test("signing out", async () => {
  renderAt("/browse");
  fireEvent.click(await screen.findByRole("button", { name: "Account: Dana" }));
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("button", { name: "Sign in with Google" })).toBeTruthy();
  expect(sent("POST", `${UR}/auth/sign-out`)).toHaveLength(1);
});

test("for you shows progress towards a list", async () => {
  mine.ratings = [1, 2, 3].map((id) => ({ tmdb_id: id, stars: 4, updated_at: "" }));
  renderAt("/");
  expect(await screen.findByText("3 of 10 rated")).toBeTruthy();
  expect(screen.getByText("Rate 7 more to open your list.")).toBeTruthy();
  expect(screen.getByRole("img", { name: "3 of 10 tickets filled" })).toBeTruthy();
});

test("when users-ratings is down, home offers to try signing in again", async () => {
  answers[`GET ${UR}/me`] = 503;
  renderAt("/");
  expect(await screen.findByText("Sign-in is unavailable right now.")).toBeTruthy();
  answers[`GET ${UR}/me`] = () => DANA;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("0 of 10 rated")).toBeTruthy();
});

test("rate, change and remove a rating on the movie page", async () => {
  renderAt("/movies/1");
  const rating = await screen.findByRole("group", { name: "Your rating" });
  fireEvent.click(within(rating).getByRole("button", { name: "4 of 5 stars" }));
  await vi.waitFor(() =>
    expect(
      within(rating).getByRole("button", { name: "4 of 5 stars" }).getAttribute("aria-pressed"),
    ).toBe("true"),
  );
  expect(sent("PUT", `${UR}/me/ratings/1`)[0].body).toEqual({ stars: 4 });
  fireEvent.click(within(rating).getByRole("button", { name: "2 of 5 stars" }));
  await vi.waitFor(() => expect(sent("PUT", `${UR}/me/ratings/1`)[1].body).toEqual({ stars: 2 }));
  fireEvent.click(await screen.findByRole("button", { name: "Remove rating" }));
  await vi.waitFor(() =>
    expect(screen.queryByRole("button", { name: "Remove rating" })).toBeNull(),
  );
  expect(sent("DELETE", `${UR}/me/ratings/1`)).toHaveLength(1);
});

test("add to and remove from the watchlist on the movie page", async () => {
  renderAt("/movies/1");
  fireEvent.click(await screen.findByRole("button", { name: "Add to watchlist" }));
  const added = await screen.findByRole("button", { name: "On your watchlist, press to remove" });
  expect(added.textContent).toContain("On your watchlist");
  fireEvent.click(added);
  expect(await screen.findByRole("button", { name: "Add to watchlist" })).toBeTruthy();
  expect(requests.filter((r) => r.path === `${UR}/me/watchlist/1`).map((r) => r.method)).toEqual([
    "PUT",
    "DELETE",
  ]);
});

test("a rating that is not saved says so", async () => {
  answers[`PUT ${UR}/me/ratings/1`] = 503;
  renderAt("/movies/1");
  fireEvent.click(await screen.findByRole("button", { name: "5 of 5 stars" }));
  expect(await screen.findByText("That was not saved. Try again.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "5 of 5 stars" }).getAttribute("aria-pressed")).toBe(
    "false",
  );
});

test("an expired session shows the sign-in button again", async () => {
  answers[`PUT ${UR}/me/ratings/1`] = 401;
  renderAt("/movies/1");
  fireEvent.click(await screen.findByRole("button", { name: "5 of 5 stars" }));
  expect(await screen.findByText("Sign in to rate it or save it for later.")).toBeTruthy();
});

test("signed out, the movie page still shows the movie", async () => {
  signedOut();
  renderAt("/movies/1");
  expect(await screen.findByRole("heading", { name: "Arrival" })).toBeTruthy();
  expect(await screen.findByText("Sign in to rate it or save it for later.")).toBeTruthy();
});

test("rate skips answered movies and moves on after each answer", async () => {
  mine.ratings = [{ tmdb_id: 1, stars: 5, updated_at: "" }];
  renderAt("/rate");
  expect(await screen.findByRole("heading", { name: "Her" })).toBeTruthy();
  expect(await screen.findByText("Her overview.")).toBeTruthy();
  const scrolled = vi.fn();
  vi.stubGlobal("scrollTo", scrolled);
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  const moon = await screen.findByRole("heading", { name: "Moon" });
  expect(document.activeElement).toBe(moon);
  // On a phone the answer buttons are at the bottom; the next movie starts at the top.
  expect(scrolled).toHaveBeenCalledWith(0, 0);
  expect(sent("PUT", `${UR}/me/not-seen/2`)).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "3 of 5 stars" }));
  expect(await screen.findByText("You have answered every movie in the catalog.")).toBeTruthy();
  expect(screen.getByText("2 of 10 rated")).toBeTruthy();
});

test("undo takes back the answers of this visit one at a time, showing each movie again", async () => {
  mine.ratings = [{ tmdb_id: 1, stars: 5, updated_at: "" }];
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Her" });
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "4 of 5 stars" }));
  await screen.findByRole("heading", { name: "Moon" });
  fireEvent.click(screen.getByRole("button", { name: "Add to watchlist" }));
  await screen.findByText("You have answered every movie in the catalog.");
  // The recommender would suggest something else now: undo still brings back the movie.
  answers[`GET ${REC}/to-rate`] = { items: [] };

  fireEvent.click(screen.getByRole("button", { name: "Undo your answer for Moon" }));
  const moon = await screen.findByRole("heading", { name: "Moon" });
  expect(document.activeElement).toBe(moon);
  expect(sent("DELETE", `${UR}/me/watchlist/3`)).toHaveLength(1);

  fireEvent.click(screen.getByRole("button", { name: "Undo your answer for Her" }));
  expect(await screen.findByRole("heading", { name: "Her" })).toBeTruthy();
  expect(sent("DELETE", `${UR}/me/ratings/2`)).toHaveLength(1);
  // Ratings from before this visit are not undone here.
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

test("while an undo is saving, the movie shown cannot be answered, and the reverse", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  await screen.findByRole("heading", { name: "Her" });

  // An answer still saving: Undo waits for it.
  let saved: (response: Response) => void = () => {};
  answers[`PUT ${UR}/me/watchlist/2`] = new Promise<Response>((done) => (saved = done));
  fireEvent.click(screen.getByRole("button", { name: "Add to watchlist" }));
  fireEvent.click(screen.getByRole("button", { name: "Undo your answer for Arrival" }));
  expect(sent("DELETE", `${UR}/me/not-seen/1`)).toHaveLength(0);
  saved(new Response(null, { status: 204 }));
  await screen.findByRole("heading", { name: "Moon" });

  // An undo still saving: the movie shown waits for it.
  let undone: (response: Response) => void = () => {};
  answers[`DELETE ${UR}/me/watchlist/2`] = new Promise<Response>((done) => (undone = done));
  fireEvent.click(screen.getByRole("button", { name: "Undo your answer for Her" }));
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  expect(sent("PUT", `${UR}/me/not-seen/3`)).toHaveLength(0);
  undone(new Response(null, { status: 204 }));
  expect(await screen.findByRole("heading", { name: "Her" })).toBeTruthy();
  // Next in line is the answer before it, not one given during the undo.
  expect(screen.getByRole("button", { name: "Undo your answer for Arrival" })).toBeTruthy();
});

test("an undo that is not saved says so and keeps the movie shown", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  await screen.findByRole("heading", { name: "Her" });
  answers[`DELETE ${UR}/me/not-seen/1`] = 503;
  fireEvent.click(screen.getByRole("button", { name: "Undo your answer for Arrival" }));
  expect(await screen.findByText("That was not undone. Try again.")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Her" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Undo your answer for Arrival" })).toBeTruthy();
});

test("add to watchlist on the rate page moves on too, and says how it differs", async () => {
  renderAt("/rate");
  expect(
    await screen.findByText("Haven't seen: skip it. Watchlist: skip it and save it for later."),
  ).toBeTruthy();
  fireEvent.click(await screen.findByRole("button", { name: "Add to watchlist" }));
  expect(await screen.findByRole("heading", { name: "Her" })).toBeTruthy();
  expect(sent("PUT", `${UR}/me/watchlist/1`)).toHaveLength(1);
});

test("the movie on rate links to its page, which leads back to the same movie", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  // Poster, title and "More about it" all open the page; only the last is a Tab stop.
  const title = within(screen.getByRole("heading", { name: "Arrival" })).getByRole("link");
  expect(title.getAttribute("href")).toBe("/movies/1");
  expect(title.tabIndex).toBe(-1);
  const poster = document.querySelector<HTMLAnchorElement>(".rate-poster")!;
  expect(poster.getAttribute("href")).toBe("/movies/1");
  expect(poster.tabIndex).toBe(-1);
  expect(poster.getAttribute("aria-hidden")).toBe("true");
  const more = screen.getByRole("link", { name: "More about it: Arrival" });
  expect(more.getAttribute("href")).toBe("/movies/1");
  expect(more.textContent).toBe("More about it: Arrival →");
  fireEvent.click(more);
  expect(await screen.findByRole("heading", { level: 1, name: "Arrival" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "← Back to rating" }));
  expect(await screen.findByRole("heading", { level: 2, name: "Arrival" })).toBeTruthy();
});

test("the answer controls on rate answer and do not open the movie page", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  fireEvent.click(screen.getByRole("button", { name: "4 of 5 stars" }));
  expect(await screen.findByRole("heading", { level: 2, name: "Her" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "← Back to rating" })).toBeNull();
});

test("a movie page not opened from rate has no way back to rating", async () => {
  renderAt("/movies/1");
  expect(await screen.findByRole("heading", { level: 1, name: "Arrival" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "← Back to rating" })).toBeNull();
});

test("a movie page that fails to load still leads back to rating", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  answers["GET /api/catalog/movies/1"] = 503;
  fireEvent.click(screen.getByRole("link", { name: "More about it: Arrival" }));
  expect(await screen.findByText("The movie could not be loaded.")).toBeTruthy();
  answers["GET /api/catalog/movies/1"] = MOVIES[0];
  fireEvent.click(screen.getByRole("button", { name: "← Back to rating" }));
  expect(await screen.findByRole("heading", { level: 2, name: "Arrival" })).toBeTruthy();
});

test("undo still works after a look at the movie page", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  await screen.findByRole("heading", { name: "Her" });
  fireEvent.click(screen.getByRole("link", { name: "More about it: Her" }));
  fireEvent.click(await screen.findByRole("button", { name: "← Back to rating" }));
  await screen.findByRole("heading", { level: 2, name: "Her" });
  fireEvent.click(screen.getByRole("button", { name: "Undo your answer for Arrival" }));
  expect(await screen.findByRole("heading", { level: 2, name: "Arrival" })).toBeTruthy();
  expect(sent("DELETE", `${UR}/me/not-seen/1`)).toHaveLength(1);
});

test("rate opened another way after the movie page starts a new visit, without undo", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  await screen.findByRole("heading", { name: "Her" });
  fireEvent.click(screen.getByRole("link", { name: "More about it: Her" }));
  await screen.findByRole("heading", { level: 1, name: "Her" });
  fireEvent.click(screen.getByRole("link", { name: "Browse" }));
  fireEvent.click(screen.getByRole("link", { name: "Rate" }));
  await screen.findByRole("heading", { level: 2, name: "Her" });
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

test("an undone answer is not offered again when rate is reached by back later", async () => {
  // A router whose history can go back, like the browser's Back.
  const router = createMemoryRouter([{ path: "*", element: <App /> }], {
    initialEntries: ["/rate"],
  });
  render(<RouterProvider router={router} />);
  await screen.findByRole("heading", { name: "Arrival" });
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  await screen.findByRole("heading", { name: "Her" });
  fireEvent.click(screen.getByRole("link", { name: "More about it: Her" }));
  fireEvent.click(await screen.findByRole("button", { name: "← Back to rating" }));
  await screen.findByRole("heading", { level: 2, name: "Her" });
  fireEvent.click(screen.getByRole("button", { name: "Undo your answer for Arrival" }));
  await screen.findByRole("heading", { level: 2, name: "Arrival" });
  fireEvent.click(screen.getByRole("link", { name: "Browse" }));
  await act(() => router.navigate(-1));
  await screen.findByRole("heading", { level: 2, name: "Arrival" });
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

test("a saved visit that is broken or another user's is ignored", async () => {
  for (const rateVisit of [null, "x", {}, { userId: 1, history: [null, { tmdbId: "1" }] }]) {
    renderAt({ pathname: "/rate", state: { rateVisit } });
    expect(await screen.findByRole("heading", { level: 2, name: "Arrival" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
    cleanup();
  }
  const visit = { history: [{ tmdbId: 1, title: "Arrival", kind: "notSeen" }] };
  renderAt({ pathname: "/rate", state: { rateVisit: { userId: 2, ...visit } } });
  await screen.findByRole("heading", { level: 2, name: "Arrival" });
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

test("a movie brought back by undo and then rated on its page is not shown again", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  await screen.findByRole("heading", { name: "Her" });
  fireEvent.click(screen.getByRole("button", { name: "Undo your answer for Arrival" }));
  await screen.findByRole("heading", { level: 2, name: "Arrival" });
  fireEvent.click(screen.getByRole("link", { name: "More about it: Arrival" }));
  fireEvent.click(await screen.findByRole("button", { name: "4 of 5 stars" }));
  await screen.findByRole("button", { name: "Remove rating" });
  fireEvent.click(screen.getByRole("button", { name: "← Back to rating" }));
  expect(await screen.findByRole("heading", { level: 2, name: "Her" })).toBeTruthy();
});

test("while an answer is saving, a click on the movie page link is ignored", async () => {
  renderAt("/rate");
  await screen.findByRole("heading", { name: "Arrival" });
  let saved: (response: Response) => void = () => {};
  answers[`PUT ${UR}/me/not-seen/1`] = new Promise<Response>((done) => (saved = done));
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  fireEvent.click(screen.getByRole("link", { name: "More about it: Arrival" }));
  expect(screen.queryByRole("heading", { level: 1, name: "Arrival" })).toBeNull();
  saved(new Response(null, { status: 204 }));
  expect(await screen.findByRole("heading", { level: 2, name: "Her" })).toBeTruthy();
});

test("my movies shows the watchlist and the ratings with their stars", async () => {
  mine.watchlist = [{ tmdb_id: 3, added_at: "" }];
  mine.ratings = [{ tmdb_id: 2, stars: 4, updated_at: "" }];
  renderAt("/me");
  const watchlist = await screen.findByRole("region", { name: "Watchlist" });
  expect(await within(watchlist).findByRole("link", { name: /Moon/ })).toBeTruthy();
  const ratings = screen.getByRole("region", { name: "Your ratings" });
  const her = await within(ratings).findByRole("link", { name: /Her/ });
  expect(within(her).getByRole("img", { name: "You gave it 4 of 5 stars" })).toBeTruthy();
  const ids = requests.find((r) => r.path === "/api/catalog/movies");
  expect(ids).toBeTruthy();
});

test("when users-ratings is down, the movie page and header say so", async () => {
  answers[`GET ${UR}/me`] = 503;
  renderAt("/movies/1");
  expect(await screen.findByRole("heading", { name: "Arrival" })).toBeTruthy();
  expect(await screen.findByText("Your ratings could not be loaded.")).toBeTruthy();
  expect(screen.getByText("Sign-in is unavailable")).toBeTruthy();
  answers[`GET ${UR}/me`] = () => DANA;
  fireEvent.click(screen.getAllByRole("button", { name: "Try again" })[0]);
  expect(await screen.findByRole("group", { name: "Your rating" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Account: Dana" })).toBeTruthy();
});

test("my movies says when catalog is loading, failed, or no longer has a movie", async () => {
  mine.ratings = [
    { tmdb_id: 2, stars: 4, updated_at: "" },
    { tmdb_id: 999, stars: 3, updated_at: "" },
  ];
  const catalog = answers["GET /api/catalog/movies"];
  answers["GET /api/catalog/movies"] = 503;
  renderAt("/me");
  expect(await screen.findByText("Your movies could not be loaded.")).toBeTruthy();
  answers["GET /api/catalog/movies"] = catalog;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: /Her/ })).toBeTruthy();
  expect(screen.getByText("1 movie is no longer in the catalog.")).toBeTruthy();
});

test("my movies shows loading while catalog answers", async () => {
  mine.watchlist = [{ tmdb_id: 3, added_at: "" }];
  answers["GET /api/catalog/movies"] = () => new Promise(() => {});
  renderAt("/me");
  expect(await screen.findByText("Loading movies…")).toBeTruthy();
});

function rated(count: number) {
  mine.ratings = Array.from({ length: count }, (_, i) => ({
    tmdb_id: 100 + i,
    stars: 4,
    updated_at: "",
  }));
}

function list(...items: [number, number][]) {
  return listOf("collaborative", ...items);
}

function listOf(method: string, ...items: [number, number][]) {
  return {
    items: items.map(([tmdb_id, match_pct]) => ({ tmdb_id, match_pct, method })),
    method,
    rating_count: 10,
    model_version: "v1-content",
    computed_at: "2026-12-06T10:00:00Z",
  };
}

test("rate asks the recommender, and asks again after each answer", async () => {
  answers[`GET ${REC}/to-rate`] = { items: [{ tmdb_id: 3 }, { tmdb_id: 1 }] };
  renderAt("/rate");
  expect(await screen.findByRole("heading", { name: "Moon" })).toBeTruthy();
  answers[`GET ${REC}/to-rate`] = { items: [{ tmdb_id: 2 }] };
  fireEvent.click(screen.getByRole("button", { name: "Haven't seen it" }));
  // The new list says Her, not Arrival, which was next in the old one.
  expect(await screen.findByRole("heading", { name: "Her" })).toBeTruthy();
  expect(sent("GET", `${REC}/to-rate`)).toHaveLength(2);
});

test("rate still works with the recommender down: popular movies come instead", async () => {
  answers[`GET ${REC}/to-rate`] = 503;
  renderAt("/rate");
  expect(await screen.findByRole("heading", { name: "Arrival" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "4 of 5 stars" }));
  expect(await screen.findByRole("heading", { name: "Her" })).toBeTruthy();
});

test("for you shows the best match large, then the rest with their match", async () => {
  rated(10);
  answers[REC_LIST] = list([3, 94], [1, 91], [2, 88]);
  renderAt("/");
  const top = await screen.findByRole("article", { name: "Moon" });
  expect(within(top).getByRole("img", { name: "94% match" })).toBeTruthy();
  expect(await within(top).findByText("Moon overview.")).toBeTruthy();
  // The title is the link, stretched over the whole card (CSS); no separate button.
  expect(within(top).getByRole("link", { name: "Moon" }).getAttribute("href")).toBe("/movies/3");
  expect(within(top).queryByRole("link", { name: "Open movie" })).toBeNull();
  const arrival = screen.getByRole("link", { name: /Arrival/ });
  expect(within(arrival).getByRole("img", { name: "91% match" })).toBeTruthy();
  expect(screen.getByRole("link", { name: /Her/ })).toBeTruthy();
});

test("for you switches between the three lists, and remembers", async () => {
  rated(10);
  answers[REC_LIST] = (url: URL) => {
    const method = url.searchParams.get("method");
    if (method === "similarity") return listOf("similarity", [2, 99], [1, 98]);
    if (method === "predicted") return listOf("predicted", [1, 80]);
    return list([3, 87]);
  };
  renderAt("/");
  const methods = await screen.findByRole("group", { name: "Match by" });
  const buttons = within(methods).getAllByRole("button");
  const labels = buttons.map((b) => b.textContent);
  expect(labels).toEqual(["People like you", "Predicted rating", "Similarity"]);
  expect(buttons[0].getAttribute("aria-pressed")).toBe("true");
  expect(await screen.findByRole("article", { name: "Moon" })).toBeTruthy();

  fireEvent.click(within(methods).getByRole("button", { name: "Predicted rating" }));
  expect(await screen.findByRole("article", { name: "Arrival" })).toBeTruthy();
  fireEvent.click(within(methods).getByRole("button", { name: "Similarity" }));
  const top = await screen.findByRole("article", { name: "Her" });
  expect(within(top).getByRole("img", { name: "99% match" })).toBeTruthy();
  expect(screen.queryByRole("article", { name: "Moon" })).toBeNull();
  // "People like you" leaves the method to the recommender's default.
  const asked = sent("GET", REC).map((r) => new URLSearchParams(r.search).get("method"));
  expect(asked).toEqual([null, "predicted", "similarity"]);

  // Remembered on the next visit, and the movie page follows it.
  cleanup();
  renderAt("/");
  expect(await screen.findByRole("article", { name: "Her" })).toBeTruthy();
  cleanup();
  answers[`GET ${REC}/movies/1`] = { tmdb_id: 1, match_pct: 98, method: "similarity" };
  renderAt("/movies/1");
  expect(await screen.findByRole("img", { name: "98% match" })).toBeTruthy();
  expect(sent("GET", `${REC}/movies/1`).at(-1)?.search).toBe("?method=similarity");
});

test("without the v2 model, people like you is hidden and predicted is shown", async () => {
  rated(10);
  // Without the model, the recommender's default is the predicted list.
  answers[REC_LIST] = listOf("predicted", [3, 87]);
  renderAt("/");
  expect(await screen.findByRole("article", { name: "Moon" })).toBeTruthy();
  const methods = screen.getByRole("group", { name: "Match by" });
  await vi.waitFor(() =>
    expect(within(methods).queryByRole("button", { name: "People like you" })).toBeNull(),
  );
  const predicted = within(methods).getByRole("button", { name: "Predicted rating" });
  expect(predicted.getAttribute("aria-pressed")).toBe("true");
  // The movie page also leaves the method to the recommender.
  cleanup();
  answers[`GET ${REC}/movies/1`] = { tmdb_id: 1, match_pct: 80, method: "predicted" };
  renderAt("/movies/1");
  expect(await screen.findByRole("img", { name: "80% match" })).toBeTruthy();
  expect(sent("GET", `${REC}/movies/1`).at(-1)?.search).toBe("");
});

test("for you leaves out a movie rated since the list was made", async () => {
  rated(10);
  mine.ratings.push({ tmdb_id: 1, stars: 5, updated_at: "" });
  answers[REC_LIST] = list([1, 94], [2, 91]);
  renderAt("/");
  expect(await screen.findByRole("article", { name: "Her" })).toBeTruthy();
  expect(screen.queryByText("Arrival")).toBeNull();
});

test("add to watchlist on the top pick", async () => {
  rated(10);
  answers[REC_LIST] = list([3, 94]);
  renderAt("/");
  fireEvent.click(await screen.findByRole("button", { name: "Add to watchlist" }));
  expect(await screen.findByRole("button", { name: "On your watchlist, press to remove" })).toBeTruthy();
  expect(sent("PUT", `${UR}/me/watchlist/3`)).toHaveLength(1);
});

test("for you with the recommender down offers to try again", async () => {
  rated(10);
  answers[REC_LIST] = 502;
  renderAt("/");
  expect(await screen.findByText("Your list could not be loaded.")).toBeTruthy();
  answers[REC_LIST] = list([2, 90]);
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("article", { name: "Her" })).toBeTruthy();
});

test("for you before the embed job has run", async () => {
  rated(10);
  answers[REC_LIST] = 503;
  renderAt("/");
  expect(await screen.findByText("Recommendations are not ready yet.")).toBeTruthy();
});

test("for you when the recommender has not heard of the 10th rating yet", async () => {
  rated(10);
  answers[REC_LIST] = 409;
  renderAt("/");
  expect(await screen.findByText(/Your list is not ready yet/)).toBeTruthy();
});

test("the movie page shows the match from 10 ratings", async () => {
  rated(10);
  answers[`GET ${REC}/movies/1`] = { tmdb_id: 1, match_pct: 87, method: "predicted" };
  renderAt("/movies/1");
  expect(await screen.findByRole("img", { name: "87% match" })).toBeTruthy();
  expect(screen.getByText("your match")).toBeTruthy();
});

test("the movie page switches the method too, and for you follows it", async () => {
  rated(10);
  answers[`GET ${REC}/movies/1`] = (url: URL) =>
    url.searchParams.get("method") === "similarity"
      ? { tmdb_id: 1, match_pct: 64, method: "similarity" }
      : { tmdb_id: 1, match_pct: 87, method: "collaborative" };
  renderAt("/movies/1");
  expect(await screen.findByRole("img", { name: "87% match" })).toBeTruthy();
  const methods = screen.getByRole("group", { name: "Match by" });
  const pressed = within(methods).getByRole("button", { name: "People like you" });
  expect(pressed.getAttribute("aria-pressed")).toBe("true");

  fireEvent.click(within(methods).getByRole("button", { name: "Similarity" }));
  expect(await screen.findByRole("img", { name: "64% match" })).toBeTruthy();
  expect(sent("GET", `${REC}/movies/1`).at(-1)?.search).toBe("?method=similarity");

  cleanup();
  answers[REC_LIST] = listOf("similarity", [2, 99]);
  renderAt("/");
  expect(await screen.findByRole("article", { name: "Her" })).toBeTruthy();
  expect(sent("GET", REC).at(-1)?.search).toContain("method=similarity");
});

test("the movie page shows no match when another method's fails", async () => {
  rated(10);
  answers[`GET ${REC}/movies/1`] = (url: URL) =>
    url.searchParams.get("method") === "similarity"
      ? 503
      : { tmdb_id: 1, match_pct: 87, method: "collaborative" };
  renderAt("/movies/1");
  expect(await screen.findByRole("img", { name: "87% match" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Similarity" }));
  await vi.waitFor(() => expect(screen.queryByRole("img", { name: /match/ })).toBeNull());
  // The buttons stay, to switch back.
  fireEvent.click(screen.getByRole("button", { name: "People like you" }));
  expect(await screen.findByRole("img", { name: "87% match" })).toBeTruthy();
});

test("the movie page hides people like you without the v2 model", async () => {
  rated(10);
  answers[`GET ${REC}/movies/1`] = { tmdb_id: 1, match_pct: 80, method: "predicted" };
  renderAt("/movies/1");
  expect(await screen.findByRole("img", { name: "80% match" })).toBeTruthy();
  const methods = screen.getByRole("group", { name: "Match by" });
  expect(within(methods).queryByRole("button", { name: "People like you" })).toBeNull();
  const predicted = within(methods).getByRole("button", { name: "Predicted rating" });
  expect(predicted.getAttribute("aria-pressed")).toBe("true");
});

test("the movie page asks for more ratings before showing a match", async () => {
  rated(7);
  renderAt("/movies/1");
  expect(await screen.findByRole("link", { name: "Rate 3 more" })).toBeTruthy();
  expect(sent("GET", `${REC}/movies/1`)).toHaveLength(0);
});

test("the movie page works without a match when the recommender is down", async () => {
  rated(10);
  answers[`GET ${REC}/movies/1`] = 503;
  renderAt("/movies/1");
  expect(await screen.findByRole("group", { name: "Your rating" })).toBeTruthy();
  await vi.waitFor(() => expect(sent("GET", `${REC}/movies/1`)).toHaveLength(1));
  expect(screen.queryByRole("img", { name: /match/ })).toBeNull();
});

const WHY = "/api/ai/explanations/1";

function explanation(tmdb_id: number, text: string) {
  return { tmdb_id, text, based_on: [100], cached: false };
}

test("the top pick says why you'll like it", async () => {
  rated(10);
  answers[REC_LIST] = list([3, 94], [1, 91]);
  answers[`GET ${WHY}/3`] = explanation(3, "You gave Arrival 5 stars, and Moon is just as quiet.");
  renderAt("/");
  const top = await screen.findByRole("article", { name: "Moon" });
  const why = await within(top).findByRole("region", { name: "Why you'll like it" });
  expect(await within(why).findByText(/You gave Arrival 5 stars/)).toBeTruthy();
  // Only the top pick asks; the grid does not.
  expect(sent("GET", `${WHY}/1`)).toHaveLength(0);
});

test("why you'll like it shows a placeholder while it loads", async () => {
  rated(10);
  answers[`GET ${WHY}/1`] = () => new Promise(() => {});
  renderAt("/movies/1");
  const why = await screen.findByRole("region", { name: "Why you'll like it" });
  expect(within(why).getByRole("status", { name: "Loading why you'll like it" })).toBeTruthy();
  expect(why.getAttribute("aria-busy")).toBe("true");
});

test("the movie page says why you'll like it", async () => {
  rated(10);
  answers[`GET ${WHY}/1`] = explanation(1, "You gave Moon 5 stars.");
  renderAt("/movies/1");
  expect(await screen.findByText("You gave Moon 5 stars.")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Why you'll like it" })).toBeTruthy();
});

test("each sentence of the explanation is its own bullet, after a sparkle", async () => {
  rated(10);
  answers[`GET ${WHY}/1`] = explanation(1, "You gave Moon 5 stars.\n\nIt is just as quiet.\n");
  renderAt("/movies/1");
  const why = await screen.findByRole("region", { name: "Why you'll like it" });
  const points = await within(why).findAllByRole("listitem");
  expect(points.map((p) => p.textContent)).toEqual(["You gave Moon 5 stars.", "It is just as quiet."]);
  // Decoration only: the heading is read as its words alone.
  const sparkle = within(why).getByRole("heading").querySelector("svg");
  expect(sparkle?.getAttribute("aria-hidden")).toBe("true");
});

test("with the ai service or Bedrock down, the page leaves it out and works", async () => {
  rated(10);
  answers[REC_LIST] = list([3, 94], [1, 91]);
  answers[`GET ${WHY}/3`] = 503;
  renderAt("/");
  const top = await screen.findByRole("article", { name: "Moon" });
  await vi.waitFor(() => expect(sent("GET", `${WHY}/3`)).toHaveLength(1));
  await vi.waitFor(() =>
    expect(within(top).queryByRole("heading", { name: "Why you'll like it" })).toBeNull(),
  );
  expect(within(top).getByRole("img", { name: "94% match" })).toBeTruthy();
  expect(screen.getByRole("link", { name: /Arrival/ })).toBeTruthy();
});

test("under 10 ratings there is no explanation and nothing is asked", async () => {
  rated(7);
  renderAt("/movies/1");
  expect(await screen.findByRole("link", { name: "Rate 3 more" })).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Why you'll like it" })).toBeNull();
  expect(sent("GET", `${WHY}/1`)).toHaveLength(0);
});

test("signed out, the movie page asks for no explanation", async () => {
  signedOut();
  renderAt("/movies/1");
  expect(await screen.findByRole("heading", { name: "Arrival" })).toBeTruthy();
  expect(sent("GET", `${WHY}/1`)).toHaveLength(0);
});
