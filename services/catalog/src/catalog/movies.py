"""Browse, search and movie details. Reads only our database, never TMDB or OMDB."""

from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, false, func, select
from sqlalchemy.orm import Session

from moviepilot_common import ProblemError

from .models import Movie
from .search import normalize

MAX_ID = 2**31 - 1
router = APIRouter(tags=["movies"])


class Sort(StrEnum):
    popular = "popular"
    newest = "newest"
    imdb = "imdb"


class MovieSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tmdb_id: int
    title: str
    year: int | None
    poster_path: str | None
    imdb_rating: float | None


class MovieDetail(MovieSummary):
    imdb_id: str | None
    runtime: int | None
    genres: list[str]
    director: str | None
    cast: list[str]
    overview: str | None
    tmdb_score: float | None
    metacritic: int | None


class MoviePage(BaseModel):
    items: list[MovieSummary]
    total: int
    page: int
    page_size: int


def get_session(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
# Postgres text cannot hold a NUL character.
NoNul = Query(max_length=100, pattern=r"^[^\x00]*$")


@router.get("/movies")
def list_movies(
    session: SessionDep,
    query: Annotated[str, NoNul] = "",
    genre: Annotated[str | None, NoNul] = None,
    sort: Sort = Sort.popular,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 24,
    # A list, not a nullable one: a query string cannot say "null". Empty means every movie.
    ids: Annotated[
        list[Annotated[int, Field(ge=1, le=MAX_ID)]],
        Query(max_length=100, description="Only these movies, e.g. a user's watchlist"),
    ] = [],  # noqa: B006 (FastAPI copies the default for each request)
) -> MoviePage:
    matches = select(Movie)
    if ids:
        matches = matches.where(Movie.tmdb_id.in_(ids))
    # Every word must appear, in any order.
    words = normalize(query).split()
    if query.strip() and not words:
        matches = matches.where(false())
    for word in words:
        matches = matches.where(Movie.search_text.contains(word, autoescape=True))
    if genre is not None:
        matches = matches.where(Movie.genres.contains([genre]))
    if words and sort is Sort.popular:
        # "wall-e" also matches The Wolf of Wall Street, but the exact words in order come first.
        # The spaces keep "E.T." from matching inside "the two". The last word may be unfinished.
        phrase = func.concat(" ", Movie.search_text).contains(
            f" {' '.join(words)}", autoescape=True
        )
        matches = matches.order_by(phrase.desc())
    total = session.scalar(select(func.count()).select_from(matches.subquery()))
    movies = session.scalars(
        _ordered(matches, sort).limit(page_size).offset((page - 1) * page_size)
    ).all()
    return MoviePage(
        items=[MovieSummary.model_validate(movie) for movie in movies],
        total=total or 0,
        page=page,
        page_size=page_size,
    )


def _ordered(movies: Select[tuple[Movie]], sort: Sort) -> Select[tuple[Movie]]:
    if sort is Sort.newest:
        movies = movies.order_by(Movie.year.desc().nulls_last())
    elif sort is Sort.imdb:
        movies = movies.order_by(Movie.imdb_rating.desc().nulls_last())
    # The id makes the order stable. Pages can still overlap if a score changes in between.
    return movies.order_by(Movie.tmdb_votes.desc(), Movie.tmdb_id)


@router.get("/movies/{tmdb_id}")
def get_movie(session: SessionDep, tmdb_id: Annotated[int, Path(ge=1, le=MAX_ID)]) -> MovieDetail:
    movie = session.get(Movie, tmdb_id)
    if movie is None:
        raise ProblemError(404, "movie_not_found", "This movie is not in the catalog")
    return MovieDetail.model_validate(movie)


@router.get("/genres")
def list_genres(session: SessionDep) -> list[str]:
    genre = func.unnest(Movie.genres).label("genre")
    return list(session.scalars(select(genre).distinct().order_by(genre)))
