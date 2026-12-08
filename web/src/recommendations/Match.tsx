import { useState } from "react";
import { Link } from "react-router";
import { useAccount } from "../account/AccountProvider";
import { RATINGS_FOR_A_LIST } from "../account/types";
import { useApi } from "../api";
import { methodQuery, useMatchMethod } from "./method";
import { MethodToggle, shownMethod } from "./MethodToggle";
import { RECOMMENDER, type Match, type Method } from "./types";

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

/** By the method picked here or on "For you": one choice, remembered for both. */
function LoadedMatch({ userId, tmdbId }: { userId: number; tmdbId: number }) {
  const [method, setMethod] = useMatchMethod();
  // Kept across methods: whether the v2 model is missing, learnt from the first answer.
  const [served, setServed] = useState<Method>();
  const query = methodQuery(method);
  const { data, error } = useApi<Match>(
    `${RECOMMENDER}/${userId}/movies/${tmdbId}${query ? `?${query}` : ""}`,
  );
  const servedMethod = method === "collaborative" ? data?.method : undefined;
  if (servedMethod && servedMethod !== served) setServed(servedMethod);
  // The last answer stays up while another method's loads, so the buttons do not jump. If that
  // fails, no number is shown (never the other method's), but the buttons stay to switch back.
  const [last, setLast] = useState<Match>();
  if (data && data !== last) setLast(data);
  if (!last) return null; // Nothing loaded yet, or the recommender cannot say.
  const shown = error ? undefined : (data ?? last);
  return (
    <div className="movie-match">
      {shown && (
        <div className="match-row">
          <MatchTicket pct={shown.match_pct} size="large" />
          <span className="match-label" aria-hidden="true">
            your match
          </span>
        </div>
      )}
      <MethodToggle
        shown={shownMethod(method, servedMethod ?? served)}
        modelMissing={served === "predicted"}
        onChoose={setMethod}
      />
    </div>
  );
}
