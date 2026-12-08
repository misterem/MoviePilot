import { useAccount } from "../account/AccountProvider";
import { RATINGS_FOR_A_LIST } from "../account/types";
import { useApi } from "../api";
import { type Explanation, EXPLANATIONS } from "./types";

type Level = "h2" | "h3";

/** Why the signed-in user may like a movie, from the ai service. It is extra: while it loads,
 * two grey lines hold its place, and if it cannot be made the section is left out. */
export function WhyYoullLikeIt({ tmdbId, level }: { tmdbId: number; level: Level }) {
  const { user, answers } = useAccount();
  if (!user || !answers || answers.ratings.length < RATINGS_FOR_A_LIST) return null;
  // A changed rating may change what it is based on, so a new key loads it again.
  const ratings = answers.ratings.map((r) => `${r.tmdb_id}:${r.stars}`).join(",");
  return <LoadedWhy key={ratings} userId={user.id} tmdbId={tmdbId} level={level} />;
}

function LoadedWhy({ userId, tmdbId, level }: { userId: number; tmdbId: number; level: Level }) {
  const { data, error } = useApi<Explanation>(`${EXPLANATIONS}/${userId}/${tmdbId}`);
  if (error) return null;
  const Heading = level;
  const id = `why-${tmdbId}`;
  return (
    <section className="why" aria-labelledby={id} aria-busy={!data}>
      <Heading id={id} className="why-title">
        <Sparkle />
        Why you'll like it
      </Heading>
      {data ? (
        <ul className="why-points">
          {points(data.text).map((point, i) => (
            // The order never changes, and two points may read the same.
            <li key={i}>{point}</li>
          ))}
        </ul>
      ) : (
        <div className="why-loading" role="status" aria-label="Loading why you'll like it">
          <span />
          <span />
        </div>
      )}
    </section>
  );
}

/** The explanation has one sentence per line; each becomes a bullet. */
function points(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/** Marks the text as written by AI: one large four-pointed star and two small ones. Drawn
 * in the text colour; decoration only, so screen readers skip it. */
function Sparkle() {
  return (
    <svg className="why-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M15 4c.6 3.9 1.9 5.2 5.8 5.8v.4c-3.9.6-5.2 1.9-5.8 5.8h-.4c-.6-3.9-1.9-5.2-5.8-5.8v-.4c3.9-.6 5.2-1.9 5.8-5.8z" />
      <path d="M6.5 2c.3 1.9.9 2.6 2.8 2.9v.3c-1.9.3-2.5.9-2.8 2.8h-.3c-.3-1.9-.9-2.5-2.8-2.8v-.3c1.9-.3 2.5-1 2.8-2.9z" />
      <path d="M6.5 14c.3 1.9.9 2.6 2.8 2.9v.3c-1.9.3-2.5.9-2.8 2.8h-.3c-.3-1.9-.9-2.5-2.8-2.8v-.3c1.9-.3 2.5-1 2.8-2.9z" />
    </svg>
  );
}
