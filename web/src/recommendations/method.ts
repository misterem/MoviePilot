import { useState } from "react";
import type { Method } from "./types";

/** The toggle's options, the default first. */
export const METHODS: { value: Method; label: string; about: string }[] = [
  {
    value: "collaborative",
    label: "People like you",
    about:
      "How many stars you would likely give it, learned from millions of ratings by people whose taste is like yours.",
  },
  {
    value: "predicted",
    label: "Predicted rating",
    about:
      "How many stars you would likely give it, from the movies you rated that are most like it.",
  },
  {
    value: "similarity",
    label: "Similarity",
    about: "How alike it is to your taste, as a rank among all our movies.",
  },
];

const KEY = "moviepilot.match-method";

/** The query for a method. "collaborative" leaves it out: the recommender then uses it while its
 * model is loaded, and "predicted" otherwise, and says which in the answer. */
export function methodQuery(method: Method): string {
  return method === "collaborative" ? "" : `method=${method}`;
}

function stored(): Method {
  try {
    const value = localStorage.getItem(KEY);
    return METHODS.find((m) => m.value === value)?.value ?? METHODS[0].value;
  } catch {
    return METHODS[0].value; // Storage blocked: the default.
  }
}

/** The method the user picked on "For you", remembered in this browser. */
export function useMatchMethod(): [Method, (method: Method) => void] {
  const [method, setMethod] = useState(stored);
  function choose(next: Method) {
    setMethod(next);
    try {
      localStorage.setItem(KEY, next);
    } catch {
      // Not remembered, but still used on this page.
    }
  }
  return [method, choose];
}
