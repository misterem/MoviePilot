import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Sparkle } from "../Sparkle";

export const EXAMPLE_ASKS = [
  "something like Arrival but lighter, under 2h",
  "a feel-good movie for a rainy Sunday",
  "a heist movie my parents would enjoy",
  "animated, but not just for kids",
  "a short thriller I can finish before midnight",
];

/** Milliseconds per letter typed; a little uneven, like a person typing. */
export function typingDelay(letter: number): number {
  return 40 + ((letter * 37) % 50);
}
export const ERASE_MS = 16;
export const HOLD_MS = 2200;
export const GAP_MS = 450;

/** The text shown so far, and whether it is changing (the cursor blinks only when it is not). */
interface Typed {
  ask: number;
  length: number;
  erasing: boolean;
}

function reducedMotion(): boolean {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

/**
 * Types an example request, holds it, erases it, and types the next one. With "reduce motion"
 * it shows the first request, still. Pauses while the tab is hidden.
 */
function useTyping(asks: string[]): { text: string; moving: boolean } {
  const [still] = useState(reducedMotion);
  const [typed, setTyped] = useState<Typed>({
    ask: 0,
    length: still ? asks[0].length : 0,
    erasing: false,
  });

  useEffect(() => {
    if (still) return;
    const full = asks[typed.ask].length;
    let delay: number;
    let next: Typed;
    if (!typed.erasing && typed.length < full) {
      delay = typingDelay(typed.length);
      next = { ...typed, length: typed.length + 1 };
    } else if (!typed.erasing) {
      delay = HOLD_MS;
      next = { ...typed, erasing: true };
    } else if (typed.length > 0) {
      delay = ERASE_MS;
      next = { ...typed, length: typed.length - 1 };
    } else {
      delay = GAP_MS;
      next = { ask: (typed.ask + 1) % asks.length, length: 0, erasing: false };
    }
    const timer = setTimeout(() => {
      // A hidden tab waits where it is, and carries on when shown again.
      if (document.hidden) setTyped({ ...typed });
      else setTyped(next);
    }, delay);
    return () => clearTimeout(timer);
  }, [still, typed, asks]);

  const full = asks[typed.ask].length;
  const resting =
    (!typed.erasing && typed.length === full) || (typed.erasing && typed.length === 0);
  return { text: asks[typed.ask].slice(0, typed.length), moving: !still && !resting };
}

/** The Ask AI bar on the landing page: a link to Ask, showing example requests being typed. */
export function AskTyper() {
  const { text, moving } = useTyping(EXAMPLE_ASKS);
  return (
    <div className="landing-ask-wrap">
      <span className="landing-ask-label" aria-hidden="true">
        <Sparkle className="landing-ask-label-sparkle" />
        Ask AI
      </span>
      <Link
        to="/ask"
        className={`landing-ask${moving ? " landing-ask-moving" : ""}`}
        aria-label="Ask AI: ask for a movie in your own words"
      >
        <Sparkle className="landing-ask-sparkle" />
        <span className="landing-ask-text" aria-hidden="true">
          {text}
        </span>
        <span className="landing-ask-button" aria-hidden="true">
          Ask
        </span>
      </Link>
    </div>
  );
}
