from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Read from environment variables. A service adds its own by subclassing."""

    database_url: str
