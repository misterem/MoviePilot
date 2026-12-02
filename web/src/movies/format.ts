export const MISSING = "—";

export function outOfTen(score: number | null): string {
  return score === null ? MISSING : score.toFixed(1);
}

export function percent(score: number | null): string {
  return score === null ? MISSING : `${score}%`;
}

export function runtime(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
}
