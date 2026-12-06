import { Link } from "react-router";
import { usePageTitle } from "../usePageTitle";
import { useAccount } from "./AccountProvider";
import { Progress } from "./Progress";
import { SignInPrompt } from "./SignInPrompt";

/** Until the recommender exists (feature 4), this shows how far the user is towards a list. */
export function ForYouPage() {
  usePageTitle("For you");
  const { answers } = useAccount();
  return (
    <>
      <h1>For you</h1>
      <SignInPrompt why="Rate movies you have seen, and MoviePilot learns what you like." />
      {answers && (
        <>
          <Progress rated={answers.ratings.length} />
          <p>
            <Link to="/rate" className="button button-link">
              Rate movies
            </Link>
          </p>
        </>
      )}
    </>
  );
}
