import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { ERASE_MS, EXAMPLE_ASKS, GAP_MS, HOLD_MS, typingDelay } from "./AskTyper";

const UR = "/api/users-ratings";
const DANA = { id: 1, name: "Dana", email: "dana@example.com" };
const POPULAR = [
  { tmdb_id: 157336, title: "Interstellar", year: 2014, poster_path: "/i.jpg", imdb_rating: 8.7 },
  { tmdb_id: 27205, title: "Inception", year: 2010, poster_path: null, imdb_rating: 8.8 },
];

/** Answers by "METHOD path"; a number is a status, a pending promise is still loading. */
let answers: Record<string, unknown>;

beforeEach(() => {
  localStorage.clear();
  answers = {
    [`GET ${UR}/me`]: 401,
    [`GET ${UR}/me/movies`]: { ratings: [], watchlist: [], not_seen: [] },
    [`GET ${UR}/auth/config`]: { google_client_id: "client-id" },
    "GET /api/catalog/movies": { items: POPULAR, total: 5000 },
  };
  vi.stubGlobal("scrollTo", () => {});
  vi.stubGlobal("fetch", (path: string, init?: RequestInit) => {
    const url = new URL(path, "http://localhost");
    const answer = answers[`${init?.method ?? "GET"} ${url.pathname}`] ?? 404;
    if (answer instanceof Promise) return answer;
    if (typeof answer === "number") return Promise.resolve(new Response(null, { status: answer }));
    return Promise.resolve(Response.json(answer));
  });
  vi.stubGlobal("google", {
    accounts: {
      id: {
        initialize: () => {},
        renderButton: (parent: HTMLElement) => {
          const button = document.createElement("button");
          button.textContent = "Sign in with Google";
          parent.replaceChildren(button);
        },
        disableAutoSelect: () => {},
      },
    },
  });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

const HEADLINE = "Know how much you'll like a movie before you press play.";
const never = new Promise<Response>(() => {});

test("signed out, home is the landing page: headline, fan, Ask, sign-in and steps", async () => {
  renderAt("/");
  const main = screen.getByRole("main");
  expect(await within(main).findByRole("heading", { level: 1, name: HEADLINE })).toBeTruthy();
  for (const [title, id] of [
    ["Paddington 2", 346648],
    ["Arrival", 329865],
    ["Whiplash", 244786],
  ] as const) {
    expect(within(main).getByRole("link", { name: title }).getAttribute("href")).toBe(
      `/movies/${id}`,
    );
  }
  const ask = within(main).getByRole("link", { name: "Ask AI: ask for a movie in your own words" });
  expect(ask.getAttribute("href")).toBe("/ask");
  expect(await within(main).findByRole("button", { name: "Sign in with Google" })).toBeTruthy();
  expect(
    within(main)
      .getAllByRole("heading", { level: 3 })
      .map((h) => h.textContent),
  ).toEqual(["Rate ten movies", "Get your match %", "See why", "Ask for tonight"]);
});

test("the first link in the navigation says Home to a visitor and For you once signed in", async () => {
  renderAt("/");
  const nav = screen.getByRole("navigation");
  expect(await within(nav).findByRole("link", { name: "Home" })).toBeTruthy();
  cleanup();
  answers[`GET ${UR}/me`] = DANA;
  renderAt("/");
  expect(await screen.findByText("0 of 10 rated")).toBeTruthy();
  expect(
    within(screen.getByRole("navigation")).getByRole("link", { name: "For you" }),
  ).toBeTruthy();
});

test("popular now shows catalog movies and how many there are to browse", async () => {
  renderAt("/");
  expect(await screen.findByRole("heading", { name: "Popular now" })).toBeTruthy();
  expect((await screen.findByRole("link", { name: "Interstellar" })).getAttribute("href")).toBe(
    "/movies/157336",
  );
  // No poster: the title on a plain card, as everywhere else.
  expect(screen.getByRole("link", { name: "Inception" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Browse all 5,000" }).getAttribute("href")).toBe(
    "/browse",
  );
});

test("while catalog loads, popular now waits; if it fails, it is left out and the rest stays", async () => {
  answers["GET /api/catalog/movies"] = never;
  renderAt("/");
  expect(await screen.findByRole("status", { name: "Loading popular movies" })).toBeTruthy();
  cleanup();
  answers["GET /api/catalog/movies"] = 503;
  renderAt("/");
  expect(await screen.findByRole("button", { name: "Sign in with Google" })).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Popular now" })).toBeNull();
  expect(screen.getByRole("heading", { level: 1, name: HEADLINE })).toBeTruthy();
});

test("with users-ratings down, home is still the landing page, with a way to try again", async () => {
  answers[`GET ${UR}/me`] = 503;
  answers["GET /api/catalog/movies"] = 503;
  renderAt("/");
  expect(await screen.findByText("Sign-in is unavailable right now.")).toBeTruthy();
  expect(screen.getByRole("heading", { level: 1, name: HEADLINE })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Arrival" })).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  answers[`GET ${UR}/me`] = DANA;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("0 of 10 rated")).toBeTruthy();
});

test("while the account loads, a new visitor sees the landing page at once", () => {
  answers[`GET ${UR}/me`] = never;
  renderAt("/");
  expect(screen.getByRole("heading", { level: 1, name: HEADLINE })).toBeTruthy();
});

test("a browser signed in last time waits for the account instead of showing the landing page", async () => {
  answers[`GET ${UR}/me`] = DANA;
  renderAt("/");
  expect(await screen.findByText("0 of 10 rated")).toBeTruthy();
  cleanup();
  answers[`GET ${UR}/me`] = never;
  renderAt("/");
  expect(screen.queryByRole("heading", { name: HEADLINE })).toBeNull();
  expect(screen.getByRole("heading", { level: 1, name: "For you" })).toBeTruthy();
});

test("signing out forgets that guess", async () => {
  answers[`GET ${UR}/me`] = DANA;
  answers[`POST ${UR}/auth/sign-out`] = 204;
  renderAt("/");
  fireEvent.click(await screen.findByRole("button", { name: "Account: Dana" }));
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("heading", { level: 1, name: HEADLINE })).toBeTruthy();
  cleanup();
  answers[`GET ${UR}/me`] = never;
  renderAt("/");
  expect(screen.getByRole("heading", { level: 1, name: HEADLINE })).toBeTruthy();
});

test("the Ask bar types an example, holds it, erases it, and types the next", async () => {
  vi.useFakeTimers();
  answers[`GET ${UR}/me`] = never;
  answers["GET /api/catalog/movies"] = never;
  renderAt("/");
  const ask = screen.getByRole("link", { name: "Ask AI: ask for a movie in your own words" });
  const typed = () => ask.querySelector(".landing-ask-text")?.textContent;
  const [first, second] = EXAMPLE_ASKS;
  expect(typed()).toBe("");

  // One timer step per act: each step is scheduled after React renders the one before.
  async function advance(...steps: number[]) {
    for (const ms of steps) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
      });
    }
  }
  const typingOf = (from: number, to: number) =>
    Array.from({ length: to - from }, (_, i) => typingDelay(from + i));

  await advance(...typingOf(0, 3));
  expect(typed()).toBe(first.slice(0, 3));
  expect(ask.className).toContain("landing-ask-moving");

  await advance(...typingOf(3, first.length));
  expect(typed()).toBe(first);
  expect(ask.className).not.toContain("landing-ask-moving"); // The cursor blinks.

  await advance(HOLD_MS - 1);
  expect(typed()).toBe(first); // Held.
  await advance(1, ...Array<number>(first.length).fill(ERASE_MS));
  expect(typed()).toBe("");
  await advance(GAP_MS, typingDelay(0));
  expect(typed()).toBe(second.slice(0, 1));
});

test("with reduce motion, the Ask bar shows the first example, still", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === "(prefers-reduced-motion: reduce)",
  }));
  vi.useFakeTimers();
  answers[`GET ${UR}/me`] = never;
  renderAt("/");
  const ask = screen.getByRole("link", { name: "Ask AI: ask for a movie in your own words" });
  expect(ask.textContent).toContain(EXAMPLE_ASKS[0]);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10_000);
  });
  expect(ask.textContent).toContain(EXAMPLE_ASKS[0]);
  expect(ask.className).not.toContain("landing-ask-moving");
});

test("the landing page has the site's name as its tab title", async () => {
  renderAt("/");
  await screen.findByRole("heading", { level: 1, name: HEADLINE });
  expect(document.title).toBe("MoviePilot");
});
