import { useEffect } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router";
import { AccountMenu } from "./account/AccountMenu";
import { AccountProvider } from "./account/AccountProvider";
import { ForYouPage } from "./account/ForYouPage";
import { MyMoviesPage } from "./account/MyMoviesPage";
import { RatePage } from "./account/RatePage";
import { AskPage } from "./ask/AskPage";
import { BrowsePage } from "./movies/BrowsePage";
import { MoviePage } from "./movies/MoviePage";
import { Sparkle } from "./Sparkle";
import { StatusPage } from "./StatusPage";
import { useShowsLanding } from "./landing/useShowsLanding";
import { usePageTitle } from "./usePageTitle";
import { Wordmark } from "./Wordmark";

export function App() {
  return (
    <AccountProvider>
      <Frame />
    </AccountProvider>
  );
}

function Frame() {
  const { pathname } = useLocation();
  // A block body: newer browsers return a promise from scrollTo, and React would call it as cleanup.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  // A visitor's home is the landing page, so the first link says Home.
  const home = useShowsLanding() ? "Home" : "For you";

  return (
    <div className="page">
      <header>
        <Link to="/" className="wordmark">
          <Wordmark />
        </Link>
        <nav aria-label="Main">
          <NavLink to="/" end>
            {home}
          </NavLink>
          <NavLink to="/browse">Browse</NavLink>
          <NavLink to="/ask" className="nav-ai">
            <Sparkle className="nav-sparkle" />
            Ask AI
          </NavLink>
          <NavLink to="/rate">Rate</NavLink>
        </nav>
        <AccountMenu />
      </header>
      <main>
        <Routes>
          <Route path="/" element={<ForYouPage />} />
          <Route path="/browse" element={<BrowsePage />} />
          <Route path="/movies/:id" element={<MoviePage />} />
          <Route path="/ask" element={<AskPage />} />
          <Route path="/rate" element={<RatePage />} />
          <Route path="/me" element={<MyMoviesPage />} />
          <Route path="/status" element={<StatusPage />} />
          <Route path="*" element={<PageNotFound />} />
        </Routes>
      </main>
      <footer>
        <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
        <Link to="/status">Status</Link>
      </footer>
    </div>
  );
}

function PageNotFound() {
  usePageTitle("Page not found");
  return (
    <>
      <h1>Page not found</h1>
      <p>
        There is nothing at this address. <Link to="/browse">Browse movies</Link>
      </p>
    </>
  );
}
