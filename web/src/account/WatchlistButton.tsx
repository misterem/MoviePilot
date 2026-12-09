/** Adds a movie to the watchlist, or takes it off. The text says which state it is in, so it
 * is not a pressed/unpressed toggle: screen readers hear what a press will do. */
export function WatchlistButton({
  onWatchlist,
  busy,
  onClick,
}: {
  onWatchlist: boolean;
  busy: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={onWatchlist ? "button button-on" : "button"}
      aria-label={onWatchlist ? "On your watchlist, press to remove" : undefined}
      aria-disabled={busy}
      onClick={() => !busy && onClick()}
    >
      {onWatchlist ? "✓ On your watchlist" : "Add to watchlist"}
    </button>
  );
}
