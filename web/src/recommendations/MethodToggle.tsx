import { METHODS } from "./method";
import type { Method } from "./types";

/** The method that is really shown: "People like you" asked for, but the recommender answered with
 * "predicted" because the v2 model is not loaded. */
export function shownMethod(method: Method, served: Method | undefined): Method {
  return method === "collaborative" && served === "predicted" ? "predicted" : method;
}

/** The buttons that pick the method behind the match %, on "For you" and the movie page. Without
 * the v2 model, "People like you" is hidden. */
export function MethodToggle({
  shown,
  modelMissing,
  onChoose,
}: {
  shown: Method;
  modelMissing: boolean;
  onChoose: (method: Method) => void;
}) {
  const options = METHODS.filter((m) => m.value !== "collaborative" || !modelMissing);
  return (
    <div className="chips" role="group" aria-label="Match by">
      {options.map(({ value, label }) => (
        <button
          key={value}
          type="button"
          className="chip"
          aria-pressed={value === shown}
          onClick={() => onChoose(value)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
