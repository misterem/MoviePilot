interface Props {
  value?: number;
  onChange: (stars: number) => void;
  busy: boolean;
  size: "large" | "small";
}

/** Five star buttons. The user's own stars are yellow, like everything personal. */
export function Stars({ value = 0, onChange, busy, size }: Props) {
  return (
    <div role="group" aria-label="Your rating" className={`stars stars-${size}`}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          type="button"
          className={n <= value ? "star star-on" : "star"}
          aria-label={`${n} of 5 stars`}
          aria-pressed={n === value}
          aria-disabled={busy}
          onClick={() => !busy && onChange(n)}
        >
          ★
        </button>
      ))}
    </div>
  );
}

/** The user's stars, read-only, for a movie card. */
export function StarsShown({ stars }: { stars: number }) {
  return (
    <span className="stars-shown" role="img" aria-label={`You gave it ${stars} of 5 stars`}>
      {"★".repeat(stars)}
      <span className="stars-shown-off">{"★".repeat(5 - stars)}</span>
    </span>
  );
}
