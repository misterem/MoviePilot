export const MISSING = "—";

export function outOfTen(score: number | null): string {
  return score === null ? MISSING : score.toFixed(1);
}

/** "ja" as "Japanese"; the code itself if the browser does not know it. */
export function languageName(code: string): string {
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
}

export function runtime(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
}
