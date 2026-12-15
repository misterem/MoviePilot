import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";

beforeEach(() => vi.stubGlobal("scrollTo", () => {}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

test("every page has the main navigation; a new visitor's first link is Home", () => {
  renderAt("/");
  const nav = screen.getByRole("navigation");
  const links = within(nav).getAllByRole("link");
  expect(links.map((link) => link.textContent)).toEqual(["Home", "Browse", "Ask AI", "Rate"]);
});

test("the logo is a link home named MoviePilot", () => {
  renderAt("/browse");
  const home = screen.getByRole("link", { name: "MoviePilot" });
  expect(home.getAttribute("href")).toBe("/");
  expect(within(home).getByRole("img", { name: "MoviePilot" })).toBeTruthy();
});

test("moving to another page works when scrollTo returns a promise, as in newer browsers", async () => {
  vi.stubGlobal("scrollTo", () => Promise.resolve());
  vi.stubGlobal("fetch", () => Promise.resolve(new Response(null, { status: 503 })));
  renderAt("/nope");
  fireEvent.click(screen.getByRole("link", { name: "Ask AI" }));
  expect(await screen.findByRole("heading", { name: "What should I watch?" })).toBeTruthy();
  fireEvent.click(screen.getByRole("link", { name: "Status" }));
  expect(await screen.findByRole("heading", { name: "Status" })).toBeTruthy();
});

test("an unknown path shows a not-found page with a way back and a tab title", () => {
  renderAt("/nope");
  expect(screen.getByRole("heading", { name: "Page not found" })).toBeTruthy();
  expect(within(screen.getByRole("main")).getByRole("link", { name: "Browse movies" })).toBeTruthy();
  expect(document.title).toBe("Page not found | MoviePilot");
});

test("the status page has a tab title", () => {
  vi.stubGlobal("fetch", () => Promise.resolve(new Response(null, { status: 200 })));
  renderAt("/status");
  expect(document.title).toBe("Status | MoviePilot");
});

test("the status page shows which service is down", async () => {
  vi.stubGlobal("fetch", (url: string) =>
    Promise.resolve(new Response(null, { status: url === "/api/catalog/health" ? 503 : 200 })),
  );
  renderAt("/status");
  expect(await screen.findByText("catalog: down")).toBeTruthy();
  for (const name of ["users-ratings", "recommender", "ai"]) {
    expect(await screen.findByText(`${name}: up`)).toBeTruthy();
  }
});

test("a service that cannot be reached is shown as down", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("network error")));
  renderAt("/status");
  expect(await screen.findByText("ai: down")).toBeTruthy();
});

test("the status page shows the deployed commit, linked to it on GitHub", () => {
  vi.stubGlobal("fetch", () => Promise.resolve(new Response(null, { status: 200 })));
  vi.stubEnv("VITE_VERSION", "d457e7609452");
  renderAt("/status");
  const link = screen.getByRole("link", { name: "d457e76" });
  expect(link.getAttribute("href")).toBe(
    "https://github.com/misterem/MoviePilot/commit/d457e7609452",
  );
});

test("a build without a commit says so", () => {
  vi.stubGlobal("fetch", () => Promise.resolve(new Response(null, { status: 200 })));
  vi.stubEnv("VITE_VERSION", "");
  renderAt("/status");
  expect(screen.getByText("Version: local build")).toBeTruthy();
});

