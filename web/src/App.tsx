import { useEffect } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router";
import { AccountMenu } from "./account/AccountMenu";
import { AccountProvider } from "./account/AccountProvider";
import { ForYouPage } from "./account/ForYouPage";
import { MyMoviesPage } from "./account/MyMoviesPage";
import { RatePage } from "./account/RatePage";
import { BrowsePage } from "./movies/BrowsePage";
import { MoviePage } from "./movies/MoviePage";
import { StatusPage } from "./StatusPage";

export function App() {
  const { pathname } = useLocation();
  // A block body: newer browsers return a promise from scrollTo, and React would call it as cleanup.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  return (
    <AccountProvider>
      <div className="page">
        <header>
          <Link to="/" className="wordmark">
            MoviePilot
          </Link>
          <nav aria-label="Main">
            <NavLink to="/" end>
              For you
            </NavLink>
            <NavLink to="/browse">Browse</NavLink>
            <NavLink to="/ask">Ask</NavLink>
            <NavLink to="/rate">Rate</NavLink>
          </nav>
          <AccountMenu />
        </header>
        <main>
          <Routes>
            <Route path="/" element={<ForYouPage />} />
            <Route path="/browse" element={<BrowsePage />} />
            <Route path="/movies/:id" element={<MoviePage />} />
            <Route path="/ask" element={<Placeholder title="Ask" />} />
            <Route path="/rate" element={<RatePage />} />
            <Route path="/me" element={<MyMoviesPage />} />
            <Route path="/status" element={<StatusPage />} />
            <Route path="*" element={<h1>Page not found</h1>} />
          </Routes>
        </main>
        <footer>
          <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
          <Link to="/status">Status</Link>
        </footer>
      </div>
    </AccountProvider>
  );
}

function Placeholder({ title }: { title: string }) {
  return (
    <>
      <h1>{title}</h1>
      <p>Coming soon.</p>
    </>
  );
}
