import type { ReactNode } from "react";
import { Link } from "react-router";
import { MatchTicket } from "../recommendations/Match";
import { outOfTen } from "./format";
import { Poster } from "./Poster";
import { Value } from "./Value";
import type { MovieSummary } from "./types";

/** A poster card that opens the movie page. `note` replaces the IMDb score, e.g. your stars.
 * `match` adds the user's match % below the poster. */
export function MovieCard({
  movie,
  note,
  match,
}: {
  movie: MovieSummary;
  note?: ReactNode;
  match?: number;
}) {
  return (
    <Link to={`/movies/${movie.tmdb_id}`} className="movie-card">
      <Poster title={movie.title} path={movie.poster_path} size="w342" />
      {match !== undefined && <MatchTicket pct={match} size="small" />}
      <span className="movie-card-title">{movie.title}</span>
      <span className="movie-card-facts">
        <span>{movie.year}</span>
        {note ?? (
          <span>
            IMDb <Value text={outOfTen(movie.imdb_rating)} />
          </span>
        )}
      </span>
    </Link>
  );
}
