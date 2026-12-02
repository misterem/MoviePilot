import { NavLink, Route, Routes } from "react-router";
import { StatusPage } from "./StatusPage";

export function App() {
  return (
    <>
      <header>
        <strong>MoviePilot</strong>
        <nav>
          <NavLink to="/">For you</NavLink>
          <NavLink to="/browse">Browse</NavLink>
          <NavLink to="/ask">Ask</NavLink>
          <NavLink to="/status">Status</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Placeholder title="For you" />} />
          <Route path="/browse" element={<Placeholder title="Browse" />} />
          <Route path="/ask" element={<Placeholder title="Ask" />} />
          <Route path="/status" element={<StatusPage />} />
          <Route path="*" element={<h1>Page not found</h1>} />
        </Routes>
      </main>
    </>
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
