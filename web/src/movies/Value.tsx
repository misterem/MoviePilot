import { MISSING } from "./format";

/** A score. Screen readers would skip or misread the dash, so they get words. */
export function Value({ text }: { text: string }) {
  if (text !== MISSING) return text;
  return (
    <>
      <span aria-hidden="true">{MISSING}</span>
      <span className="visually-hidden">not available</span>
    </>
  );
}
