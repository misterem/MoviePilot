import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import type { MyMoviesResult } from "../account/types";
import type { AskResult } from "./types";

const UR = "/api/users-ratings";
const ASK = "/api/ai/agent/ask";
const DANA = { id: 1, name: "Dana", email: "dana@example.com" };
const TEN_RATINGS = Array.from({ length: 10 }, (_, i) => ({
  tmdb_id: 1000 + i,
  stars: 4,
  updated_at: "",
}));
const RESULT: AskResult = {
  summary: "similar to Arrival, lighter in tone, shorter than 2 hours",
  picks: [
    {
      tmdb_id: 926,
      title: "Galaxy Quest",
      year: 1999,
      runtime: 102,
      poster_path: null,
      match_pct: 91,
      reason: "First contact played for laughs. You gave Arrival 5 stars.",
    },
    {
      tmdb_id: 587792,
      title: "Palm Springs",
      year: 2020,
      runtime: 90,
      poster_path: null,
      match_pct: 82,
      reason: "Plays with time in a light romance.",
    },
  ],
  method: "collaborative",
};

type Answer = unknown | number | ((body: unknown) => unknown);
let requests: { method: string; path: string; body: unknown }[];
let answers: Record<string, Answer>;
let mine: MyMoviesResult;
let session: boolean;

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  requests = [];
  session = true;
  mine = { ratings: TEN_RATINGS, watchlist: [], not_seen: [] };
  answers = {
    [`GET ${UR}/me`]: () => (session ? DANA : 401),
    [`GET ${UR}/me/movies`]: () => mine,
    [`GET ${UR}/auth/config`]: { google_client_id: "client-id" },
    [`POST ${ASK}`]: RESULT,
    [`PUT ${UR}/me/watchlist/926`]: 204,
  };
  vi.stubGlobal("scrollTo", () => {});
  vi.stubGlobal("google", {
    accounts: { id: { initialize: () => {}, renderButton: () => {}, disableAutoSelect: () => {} } },
  });
  // A number is a status without a body; a missing answer is a 404.
  vi.stubGlobal("fetch", (path: string, init?: RequestInit) => {
    const url = new URL(path, "http://localhost");
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    requests.push({ method, path: url.pathname, body });
    let answer = answers[`${method} ${url.pathname}`] ?? 404;
    if (typeof answer === "function") answer = answer(body);
    if (answer instanceof Promise) return answer;
    if (typeof answer === "number") return Promise.resolve(new Response(null, { status: answer }));
    if (answer instanceof Response) return Promise.resolve(answer);
    return Promise.resolve(Response.json(answer));
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderAsk() {
  return render(
    <MemoryRouter initialEntries={["/ask"]}>
      <App />
    </MemoryRouter>,
  );
}

async function ask(text: string) {
  fireEvent.change(await screen.findByRole("textbox", { name: "Ask for a movie" }), {
    target: { value: text },
  });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
}

function asked() {
  return requests.filter((r) => r.method === "POST" && r.path === ASK);
}

test("the box grows with a long request, Enter sends it, and line breaks become spaces", async () => {
  renderAsk();
  const box = await screen.findByRole("textbox", { name: "Ask for a movie" });
  expect(box.tagName).toBe("TEXTAREA");
  expect(box.getAttribute("enterkeyhint")).toBe("send");
  // jsdom has no layout: the text's height is given, and the box takes it.
  Object.defineProperty(box, "scrollHeight", { configurable: true, get: () => 96 });
  fireEvent.change(box, { target: { value: "a 90s\ncomedy" } });
  expect((box as HTMLTextAreaElement).value).toBe("a 90s comedy");
  expect(box.style.height).toBe("96px");
  fireEvent.keyDown(box, { key: "Enter" });
  await vi.waitFor(() => expect(asked()).toHaveLength(1));
});

test("a request is answered with picks, each with its match and reason", async () => {
  renderAsk();
  await ask("Something like Arrival but lighter, under 2 h");
  expect(
    await screen.findByText(
      "Looking for: similar to Arrival, lighter in tone, shorter than 2 hours.",
    ),
  ).toBeTruthy();
  expect(asked()[0].body).toEqual({ request: "Something like Arrival but lighter, under 2 h" });
  const [first, second] = screen.getAllByRole("article");
  expect(within(first).getByRole("link", { name: "Galaxy Quest" }).getAttribute("href")).toBe(
    "/movies/926",
  );
  expect(within(first).getByRole("img", { name: "91% match" })).toBeTruthy();
  expect(within(first).getByText("1999, 1 h 42 min")).toBeTruthy();
  // The reason is labelled as one, so it is not taken for the movie's description.
  const why = within(first).getByRole("heading", { name: "Why it's for you" });
  expect(why.nextElementSibling?.textContent).toContain("You gave Arrival 5 stars");
  expect(within(second).getByRole("link", { name: "Palm Springs" })).toBeTruthy();
});

test("while waiting, the page says it can take a while and does not ask twice", async () => {
  answers[`POST ${ASK}`] = new Promise(() => {});
  renderAsk();
  await ask("a 90s comedy");
  expect(await screen.findByText(/can take up to 15 seconds/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Asking…" }));
  expect(asked()).toHaveLength(1);
});

test("the match method picked on For you is sent, except the default", async () => {
  localStorage.setItem("moviepilot.match-method", "similarity");
  renderAsk();
  await ask("a 90s comedy");
  await screen.findByText(/Looking for/);
  expect(asked()[0].body).toEqual({ request: "a 90s comedy", method: "similarity" });
});

test.each([
  [504, "No answer right now."],
  [503, "No answer right now."],
  [429, "You have asked a lot this hour."],
  [422, "Ask about movies, for example"],
])("a %i answer says what happened and keeps the request", async (status, message) => {
  answers[`POST ${ASK}`] = status;
  renderAsk();
  await ask("a 90s comedy");
  expect((await screen.findByRole("alert")).textContent).toContain(message);
  expect(
    (screen.getByRole("textbox", { name: "Ask for a movie" }) as HTMLInputElement).value,
  ).toBe("a 90s comedy");
});

test("the site's daily limit says to come back tomorrow", async () => {
  answers[`POST ${ASK}`] = Response.json(
    { type: "urn:moviepilot:problem:daily_limit_reached", status: 429 },
    { status: 429 },
  );
  renderAsk();
  await ask("a 90s comedy");
  expect((await screen.findByRole("alert")).textContent).toContain("Try again tomorrow.");
});

test("an answer with no picks says nothing fits", async () => {
  answers[`POST ${ASK}`] = { ...RESULT, picks: [] };
  renderAsk();
  await ask("a silent movie under an hour");
  expect(await screen.findByText(/Nothing fits all of that/)).toBeTruthy();
});

test("a pick can be saved for later", async () => {
  renderAsk();
  await ask("a 90s comedy");
  const [first] = await screen.findAllByRole("article");
  fireEvent.click(within(first).getByRole("button", { name: "Add to watchlist" }));
  await vi.waitFor(() =>
    expect(requests.some((r) => r.method === "PUT" && r.path === `${UR}/me/watchlist/926`)).toBe(
      true,
    ),
  );
});

test("the last answer is still there after going to a movie and back", async () => {
  const first = renderAsk();
  await ask("a 90s comedy");
  await screen.findByText(/Looking for/);
  first.unmount();
  renderAsk();
  expect(await screen.findByRole("link", { name: "Galaxy Quest" })).toBeTruthy();
  expect(
    (screen.getByRole("textbox", { name: "Ask for a movie" }) as HTMLInputElement).value,
  ).toBe("a 90s comedy");
  expect(asked()).toHaveLength(1);
});

test("another user does not see the last answer, and signing out forgets it", async () => {
  sessionStorage.setItem(
    "moviepilot.last-ask",
    JSON.stringify({ userId: 2, request: "Lee's request", result: RESULT }),
  );
  const first = renderAsk();
  expect(await screen.findByRole("textbox", { name: "Ask for a movie" })).toBeTruthy();
  expect(screen.queryByRole("link", { name: "Galaxy Quest" })).toBeNull();
  expect(sessionStorage.getItem("moviepilot.last-ask")).toBeNull();

  await ask("a 90s comedy");
  await screen.findByText(/Looking for/);
  expect(sessionStorage.getItem("moviepilot.last-ask")).toContain('"userId":1');
  answers[`POST ${UR}/auth/sign-out`] = () => {
    session = false;
    return 204;
  };
  fireEvent.click(await screen.findByRole("button", { name: /^Account:/ }));
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  await screen.findByText(/Sign in and rate a few movies/);
  expect(sessionStorage.getItem("moviepilot.last-ask")).toBeNull();
  first.unmount();
});

test("a summary that ends with a period gets only one", async () => {
  answers[`POST ${ASK}`] = { ...RESULT, summary: "a 90s comedy." };
  renderAsk();
  await ask("a 90s comedy");
  expect(await screen.findByText("Looking for: a 90s comedy.")).toBeTruthy();
});

test("under 10 ratings, the page asks for more ratings first", async () => {
  mine = { ratings: TEN_RATINGS.slice(0, 4), watchlist: [], not_seen: [] };
  renderAsk();
  expect(await screen.findByText("4 of 10 rated")).toBeTruthy();
  expect(screen.queryByRole("textbox", { name: "Ask for a movie" })).toBeNull();
});

test("signed out, the page asks to sign in", async () => {
  session = false;
  renderAsk();
  expect(await screen.findByText(/Sign in and rate a few movies/)).toBeTruthy();
  expect(screen.queryByRole("textbox", { name: "Ask for a movie" })).toBeNull();
});
