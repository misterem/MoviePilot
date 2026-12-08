import { Link } from "react-router";
import { useAccount } from "../account/AccountProvider";
import { RATINGS_FOR_A_LIST } from "../account/types";
import { useApi } from "../api";
import { methodQuery, useMatchMethod } from "./method";
import { RECOMMENDER, type Match } from "./types";

/** The match % as a yellow ticket stub: personal, like the user's stars. */
export function MatchTicket({ pct, size }: { pct: number; size: "small" | "medium" | "large" }) {
  return (
    <span className={`match match-${size}`} role="img" aria-label={`${pct}% match`}>
      {pct}%
    </span>
  );
}

/** The signed-in user's match on the movie page. Shows nothing if the recommender cannot say. */
export function MovieMatch({ tmdbId }: { tmdbId: number }) {
  const { user, answers } = useAccount();
  if (!user || !answers) return null;
  const rated = answers.ratings.length;
  if (rated < RATINGS_FOR_A_LIST) {
    const left = RATINGS_FOR_A_LIST - rated;
    return (
      <p className="quiet match-hint">
        <Link to="/rate">Rate {left} more</Link> to see your match.
      </p>
    );
  }
  // A new rating changes the match, so a new key loads it again.
  const stars = answers.ratings.find((r) => r.tmdb_id === tmdbId)?.stars ?? 0;
  return <LoadedMatch key={`${rated}-${stars}`} userId={user.id} tmdbId={tmdbId} />;
}

/** By the method picked on "For you". */
function LoadedMatch({ userId, tmdbId }: { userId: number; tmdbId: number }) {
  const [method] = useMatchMethod();
  const query = methodQuery(method);
  const { data } = useApi<Match>(
    `${RECOMMENDER}/${userId}/movies/${tmdbId}${query ? `?${query}` : ""}`,
  );
  if (!data) return null;
  return (
    <div className="match-row">
      <MatchTicket pct={data.match_pct} size="large" />
      <span className="match-label" aria-hidden="true">
        your match
      </span>
    </div>
  );
}
