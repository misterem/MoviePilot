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
        Why you'll like it
      </Heading>
      {data ? (
        <p className="why-text">{data.text}</p>
      ) : (
        <div className="why-loading" role="status" aria-label="Loading why you'll like it">
          <span />
          <span />
        </div>
      )}
    </section>
  );
}
