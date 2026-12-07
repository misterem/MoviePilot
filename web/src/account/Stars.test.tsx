import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, test } from "vitest";
import { Stars } from "./Stars";

afterEach(cleanup);

/** Stars whose save stays pending until the test makes it fail. */
function Pending({ saved }: { saved?: number }) {
  const [busy, setBusy] = useState(false);
  return (
    <>
      <Stars value={saved} size="large" busy={busy} onChange={() => setBusy(true)} />
      <button type="button" onClick={() => setBusy(false)}>
        fail
      </button>
    </>
  );
}

function starsOn() {
  return screen
    .getAllByRole("button", { name: /of 5 stars/ })
    .filter((star) => star.classList.contains("star-on")).length;
}

test("a tapped star and the ones before it are on while the rating is saved", () => {
  render(<Pending />);
  fireEvent.click(screen.getByRole("button", { name: "3 of 5 stars" }));
  expect(starsOn()).toBe(3);
});

test("after a failed save the stars show the saved rating again", () => {
  render(<Pending saved={1} />);
  fireEvent.click(screen.getByRole("button", { name: "4 of 5 stars" }));
  fireEvent.click(screen.getByRole("button", { name: "fail" }));
  expect(starsOn()).toBe(1);
});
