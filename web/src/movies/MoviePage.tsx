import { useLayoutEffect, useRef } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { MovieActions } from "../account/MovieActions";
import { ApiError, useApi } from "../api";
import { MovieMatch } from "../recommendations/Match";
import { WhyYoullLikeIt } from "../recommendations/WhyYoullLikeIt";
import { usePageTitle } from "../usePageTitle";
import { languageName, MISSING, outOfTen, runtime } from "./format";
import { Poster } from "./Poster";
import { Value } from "./Value";
import type { MovieDetail } from "./types";

export function MoviePage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  // Opened from Rate: back there to the same movie. Not on a link opened another way.
  const fromRate = (useLocation().state as { from?: string } | null)?.from === "rate";
  return (
    <>
      {fromRate && (
        <button type="button" className="link-button back-link" onClick={() => navigate(-1)}>
          ← Back to rating
        </button>
      )}
      {/* Only a number is an id. Anything else could change the path that is requested. */}
      {/^\d+$/.test(id) ? <Movie key={id} id={id} /> : <MovieNotFound />}
    </>
  );
}

function MovieNotFound() {
  usePageTitle("Movie not found");
  return (
    <>
      <h1>Movie not found</h1>
      <p>
        It is not in the catalog. <Link to="/browse">Browse movies</Link>
      </p>
    </>
  );
}

function Movie({ id }: { id: string }) {
  const { data: movie, error, retried, retry } = useApi<MovieDetail>(`/api/catalog/movies/${id}`);
  usePageTitle(movie?.title);
  const heading = useRef<HTMLHeadingElement>(null);

  // "Try again" disappears once it worked; the keyboard continues at the title.
  useLayoutEffect(() => {
    if (movie && retried) heading.current?.focus();
  }, [movie, retried]);

  if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
    return <MovieNotFound />;
  }
  if (!movie) {
    return (
      <>
        <p role={error ? "alert" : "status"}>
          {error ? "The movie could not be loaded." : "Loading movie…"}
        </p>
        {(error || retried) && (
          <button className="button" aria-disabled={!error} onClick={() => error && retry()}>
            Try again
          </button>
        )}
      </>
    );
  }

  const facts = [movie.year, movie.runtime && runtime(movie.runtime), ...movie.genres];
  // IMDb's list has the main language first; TMDB's order means nothing, so it is the fallback.
  const languages =
    movie.imdb_languages.length > 0
      ? movie.imdb_languages
      : movie.spoken_languages.map((code) => languageName(code));
  return (
    <article className="movie">
      <Poster title={movie.title} path={movie.poster_path} size="w500" />
      <div className="movie-text">
        <div>
          <h1 className="movie-title" ref={heading} tabIndex={-1}>{movie.title}</h1>
          <p className="quiet">{facts.filter(Boolean).join(", ")}</p>
        </div>
        <div className="match-and-scores">
          <MovieMatch tmdbId={movie.tmdb_id} />
          <dl className="scores">
            <Score
              name="IMDb"
              value={outOfTen(movie.imdb_rating)}
              href={movie.imdb_id ? `https://www.imdb.com/title/${movie.imdb_id}/` : undefined}
            />
            <Score name="Metacritic" value={movie.metacritic?.toString() ?? MISSING} />
            <Score name="TMDB" value={outOfTen(movie.tmdb_score)} />
          </dl>
        </div>
        <MovieActions tmdbId={movie.tmdb_id} />
        <p className="movie-overview">{movie.overview ?? "No description yet."}</p>
        <WhyYoullLikeIt tmdbId={movie.tmdb_id} level="h2" />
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
          {languages.length > 0 && (
            <>
              <dt>{languages.length > 1 ? "Languages" : "Language"}</dt>
              <dd>{languages.join(", ")}</dd>
            </>
          )}
        </dl>
      </div>
    </article>
  );
}

/** A score. With `href`, the whole tile opens that page in a new tab. */
export function Score({ name, value, href }: { name: string; value: string; href?: string }) {
  return (
    <div className={href ? "score-link" : undefined}>
      <dt>
        {href ? (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`${name} (opens in a new tab)`}
          >
            {name}
            <OutArrow />
          </a>
        ) : (
          name
        )}
      </dt>
      <dd>
        <Value text={value} />
      </dd>
    </div>
  );
}

/** "Opens another site": decoration, the link says it in words. */
function OutArrow() {
  return (
    <svg className="out-arrow" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path d="M5.5 3.5h7v7M12.5 3.5l-9 9" />
    </svg>
  );
}
