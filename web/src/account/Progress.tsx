import { RATINGS_FOR_A_LIST } from "./types";

/** "6 of 10 rated", with a ticket stub per rating. */
export function Progress({ rated }: { rated: number }) {
  const filled = Math.min(rated, RATINGS_FOR_A_LIST);
  const left = RATINGS_FOR_A_LIST - filled;
  return (
    <section className="progress">
      <div>
        <h2>{left ? `${rated} of ${RATINGS_FOR_A_LIST} rated` : `${rated} rated`}</h2>
        <p className="quiet">
          {left
            ? `Rate ${left} more to open your list.`
            : "That is enough for your list. Recommendations are coming soon."}
        </p>
      </div>
      <div
        className="tickets"
        role="img"
        aria-label={`${filled} of ${RATINGS_FOR_A_LIST} tickets filled`}
      >
        {Array.from({ length: RATINGS_FOR_A_LIST }, (_, i) => (
          <span key={i} className={i < filled ? "ticket ticket-on" : "ticket"} />
        ))}
      </div>
    </section>
  );
}
