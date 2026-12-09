export interface Pick {
  tmdb_id: number;
  title: string;
  year: number | null;
  runtime: number | null;
  poster_path: string | null;
  match_pct: number;
  reason: string;
}

/** POST /api/ai/agent/ask */
export interface AskResult {
  summary: string;
  picks: Pick[];
  method: string | null;
}
