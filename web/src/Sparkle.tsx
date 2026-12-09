/** Marks what AI wrote or does for the user: one large four-pointed star and two small ones.
 * Drawn in the current text colour (lilac, --ai, where it marks AI); decoration only, so screen
 * readers skip it. */
export function Sparkle({ className = "why-icon" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M15 4c.6 3.9 1.9 5.2 5.8 5.8v.4c-3.9.6-5.2 1.9-5.8 5.8h-.4c-.6-3.9-1.9-5.2-5.8-5.8v-.4c3.9-.6 5.2-1.9 5.8-5.8z" />
      <path d="M6.5 2c.3 1.9.9 2.6 2.8 2.9v.3c-1.9.3-2.5.9-2.8 2.8h-.3c-.3-1.9-.9-2.5-2.8-2.8v-.3c1.9-.3 2.5-1 2.8-2.9z" />
      <path d="M6.5 14c.3 1.9.9 2.6 2.8 2.9v.3c-1.9.3-2.5.9-2.8 2.8h-.3c-.3-1.9-.9-2.5-2.8-2.8v-.3c1.9-.3 2.5-1 2.8-2.9z" />
    </svg>
  );
}
