import { useEffect } from "react";
import { Link } from "react-router";
import { useAccount } from "../account/AccountProvider";
import { GoogleButton } from "../account/GoogleButton";
import { useApi } from "../api";
import { Poster } from "../movies/Poster";
import type { MoviePageResult } from "../movies/types";
import { MatchTicket } from "../recommendations/Match";
import { AskTyper } from "./AskTyper";

/** Real catalog movies, kept here so the hero needs no API: it looks the same with EC2 stopped.
 * The match numbers are illustrative; a visitor has no ratings yet. */
export const FAN = [
  {
    tmdbId: 346648,
    title: "Paddington 2",
    posterPath: "/1OJ9vkD5xPt3skC6KguyXAgagRZ.jpg",
    pct: 91,
  },
  { tmdbId: 329865, title: "Arrival", posterPath: "/pEzNVQfdzYDzVK0XqxERIw2x2se.jpg", pct: 96 },
  { tmdbId: 244786, title: "Whiplash", posterPath: "/7fn624j5lj3xTme2SgiLCeuedmO.jpg", pct: 64 },
];

const STEPS = [
  {
    title: "Rate ten movies",
    text: "Stars for the ones you've seen, skip the rest. Each movie to rate is picked from your answers so far.",
  },
  {
    title: "Get your match %",
    text: "Every movie gets a number for your taste, from a model trained on millions of MovieLens ratings.",
  },
  {
    title: "See why",
    text: "Claude explains a pick from the movies you rated that are most like it.",
    ai: true,
  },
  {
    title: "Ask for tonight",
    text: "“Something like Arrival but lighter, under 2h.” Three to five picks, with reasons.",
    ai: true,
  },
];

const POPULAR = "/api/catalog/movies?sort=popular&page_size=8";

/** What a signed-out visitor sees on the home page. */
export function LandingPage() {
  useEffect(() => {
    document.title = "MoviePilot";
  }, []);

  return (
    <div className="landing">
      <section className="landing-hero" aria-labelledby="landing-title">
        <h1 id="landing-title" className="landing-title">
          Know how much you'll like a movie before you press play.
        </h1>
        <Fan />
        <p className="landing-lede">
          Rate ten movies you've seen. MoviePilot puts your own match % on all 5,000 others, and
          says why you'll like the best ones. Then ask for tonight's movie in your own words:
        </p>
        <AskTyper />
        <SignIn />
      </section>
      <section aria-labelledby="landing-steps">
        <h2 id="landing-steps" className="visually-hidden">
          How it works
        </h2>
        <ol className="landing-steps">
          {STEPS.map((step) => (
            <li key={step.title} className={step.ai ? "landing-step-ai" : undefined}>
              <h3 className="landing-step-title">{step.title}</h3>
              <p>{step.text}</p>
            </li>
          ))}
        </ol>
      </section>
      <Popular />
    </div>
  );
}

/** Three posters fanned out, each with a match ticket. Each opens its movie page. */
function Fan() {
  return (
    <ul className="landing-fan">
      {FAN.map((movie) => (
        <li key={movie.tmdbId}>
          <Link
            to={`/movies/${movie.tmdbId}`}
            className="landing-fan-card"
            aria-label={movie.title}
          >
            <Poster title={movie.title} path={movie.posterPath} size="w500" />
            <MatchTicket pct={movie.pct} size="medium" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** Google's button; or, when users-ratings cannot be reached, a way to try again. */
function SignIn() {
  const { status, reload } = useAccount();
  if (status === "unavailable") {
    return (
      <div className="landing-sign-in">
        <p className="quiet">Sign-in is unavailable right now.</p>
        <button type="button" className="button" onClick={reload}>
          Try again
        </button>
      </div>
    );
  }
  return (
    <div className="landing-sign-in landing-google">
      <GoogleButton wide />
    </div>
  );
}

/** The most popular movies, from the catalog. Left out if they cannot be loaded. */
function Popular() {
  const { data, error } = useApi<MoviePageResult>(POPULAR);
  if (error || data?.items.length === 0) return null;
  return (
    <section className="landing-popular" aria-labelledby="landing-popular">
      <div className="landing-popular-head">
        <h2 id="landing-popular" className="landing-popular-title">
          Popular now
        </h2>
        <Link to="/browse">
          {data ? `Browse all ${data.total.toLocaleString("en")}` : "Browse all movies"}
        </Link>
      </div>
      {data ? (
        <ul className="landing-rail">
          {data.items.map((movie) => (
            <li key={movie.tmdb_id}>
              <Link to={`/movies/${movie.tmdb_id}`} className="landing-rail-card">
                <Poster title={movie.title} path={movie.poster_path} size="w342" />
                <span>{movie.title}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <ul className="landing-rail" role="status" aria-label="Loading popular movies">
          {Array.from({ length: 8 }, (_, i) => (
            <li key={i}>
              <div className="poster landing-rail-waiting" />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
