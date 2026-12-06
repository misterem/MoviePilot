import { useState } from "react";
import { useAccount } from "./AccountProvider";
import { Stars } from "./Stars";

/** Rate, change or remove a rating, and the watchlist, on the movie page. */
export function MovieActions({ tmdbId }: { tmdbId: number }) {
  const { status, answers, answersFailed, reload, rate, removeRating, setWatchlist } = useAccount();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  if (status === "signed-out") {
    return <p className="quiet">Sign in to rate it or save it for later.</p>;
  }
  if (status === "unavailable" || answersFailed) {
    return (
      <p role="alert">
        Your ratings could not be loaded.{" "}
        <button type="button" className="link-button" onClick={reload}>
          Try again
        </button>
      </p>
    );
  }
  if (!answers) {
    return (
      <p role="status" className="quiet">
        Loading your rating…
      </p>
    );
  }

  const stars = answers.ratings.find((r) => r.tmdb_id === tmdbId)?.stars;
  const onWatchlist = answers.watchlist.includes(tmdbId);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setFailed(false);
    try {
      await action();
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="movie-actions">
      <div className="movie-actions-row">
        <Stars
          value={stars}
          size="small"
          busy={busy}
          onChange={(n) => run(() => rate(tmdbId, n))}
        />
        <button
          type="button"
          className="button"
          aria-pressed={onWatchlist}
          aria-disabled={busy}
          onClick={() => !busy && run(() => setWatchlist(tmdbId, !onWatchlist))}
        >
          Want to watch
        </button>
        {stars && (
          <button
            type="button"
            className="link-button"
            aria-disabled={busy}
            onClick={() => !busy && run(() => removeRating(tmdbId))}
          >
            Remove rating
          </button>
        )}
      </div>
      {failed && <p role="alert">That was not saved. Try again.</p>}
    </div>
  );
}
