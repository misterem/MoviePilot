// Mirrors contracts/openapi/recommender.json.

/** How match % and the "For you" list are worked out; each has its own list. */
export type Method = "collaborative" | "predicted" | "similarity";

export interface Match {
  tmdb_id: number;
  match_pct: number;
  method: Method;
}

export interface RecommendationList {
  items: Match[];
  method: Method;
  rating_count: number;
  model_version: string | null;
  computed_at: string | null;
}

export interface ToRateList {
  items: { tmdb_id: number }[];
}

export const RECOMMENDER = "/api/recommender/recommendations";

// Mirrors contracts/openapi/ai.json.

/** "Why you'll like it" for one movie. */
export interface Explanation {
  tmdb_id: number;
  text: string;
  /** The rated movies it is based on, most alike first. */
  based_on: number[];
  cached: boolean;
}

export const EXPLANATIONS = "/api/ai/explanations";
