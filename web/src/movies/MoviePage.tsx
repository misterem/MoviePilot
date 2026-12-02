import { Link, useParams } from "react-router";
import { ApiError, useApi } from "../api";
import { usePageTitle } from "../usePageTitle";
import { MISSING, outOfTen, percent, runtime } from "./format";
import { Poster } from "./Poster";
import type { MovieDetail } from "./types";

export function MoviePage() {
  const { id } = useParams();
  const { data: movie, error, retry } = useApi<MovieDetail>(`/api/catalog/movies/${id}`);
  usePageTitle(movie?.title);

  if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
    return (
      <>
        <h1>Movie not found</h1>
        <p>
          It is not in the catalog. <Link to="/browse">Browse movies</Link>
        </p>
      </>
    );
  }
  if (error) {
    return (
      <div role="alert">
        <p>The movie could not be loaded.</p>
        <button className="button" onClick={retry}>
          Try again
        </button>
      </div>
    );
  }
  if (!movie) return <p className="quiet">Loading movie…</p>;

  const facts = [movie.year, movie.runtime && runtime(movie.runtime), ...movie.genres];
  return (
    <article className="movie">
      <Poster key={movie.tmdb_id} title={movie.title} path={movie.poster_path} size="w500" />
      <div className="movie-text">
        <div>
          <h1 className="movie-title">{movie.title}</h1>
          <p className="quiet">{facts.filter(Boolean).join(", ")}</p>
        </div>
        <dl className="scores">
          <Score name="IMDb" value={outOfTen(movie.imdb_rating)} />
          <Score name="Rotten Tomatoes" value={percent(movie.rt_score)} />
          <Score name="Metacritic" value={movie.metacritic?.toString() ?? MISSING} />
          <Score name="TMDB" value={outOfTen(movie.tmdb_score)} />
        </dl>
        <p className="movie-overview">{movie.overview ?? "No description yet."}</p>
        <dl className="credits">
          {movie.director && (
            <>
              <dt>Director</dt>
              <dd>{movie.director}</dd>
            </>
          )}
          {movie.cast.length > 0 && (
            <>
              <dt>Cast</dt>
              <dd>{movie.cast.join(", ")}</dd>
            </>
          )}
        </dl>
      </div>
    </article>
  );
}

function Score({ name, value }: { name: string; value: string }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{value === MISSING ? <span aria-label="not available">{MISSING}</span> : value}</dd>
    </div>
  );
}
