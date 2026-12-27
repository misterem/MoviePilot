from fastapi import FastAPI
from pydantic import Field, model_validator

from moviepilot_common import Settings, create_base_app, make_engine

from . import agent, explanations
from .clients import CatalogClient, RecommenderClient, UsersRatingsClient
from .e2e import E2eChat, E2eExplainer
from .llm import BedrockChat, BedrockExplainer
from .tracing import make_tracer


class AiSettings(Settings):
    # Checks the session cookie that users-ratings issues.
    jwt_secret: str = Field(min_length=32)
    recommender_url: str = "http://recommender:8000"
    catalog_url: str = "http://catalog:8000"
    users_ratings_url: str = "http://users-ratings:8000"
    # Claude on Bedrock. Credentials: AWS_BEARER_TOKEN_BEDROCK, or the AWS credential chain.
    # "us.": Bedrock answers from any of three US regions; this endpoint takes no plain model name.
    explain_model: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    aws_region: str = "us-east-1"
    explanations_per_hour: int = Field(default=30, ge=1)
    # All users together, per UTC day: the cap on the bill (about $0.001 each, so $0.08 a day).
    explanations_per_day: int = Field(default=80, ge=0)
    # "What should I watch?"
    agent_model: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    asks_per_hour: int = Field(default=5, ge=1)
    # All users together, per UTC day (about $0.02 each, so $0.24 a day).
    asks_per_day: int = Field(default=12, ge=0)
    # Langfuse Cloud. Empty keys turn tracing off.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_environment: str = "local"
    # The end-to-end test stack's fake Claude (e2e.py).
    e2e_fakes: bool = False

    @model_validator(mode="after")
    def _fakes_only_in_tests(self):
        if self.e2e_fakes and self.langfuse_environment == "production":
            raise ValueError("E2E_FAKES gives made-up answers: only for the test stack")
        return self


def create_app() -> FastAPI:
    settings = AiSettings()
    app = create_base_app(
        "ai", make_engine(settings.database_url), [explanations.router, agent.router]
    )
    app.state.settings = settings
    app.state.recommender = RecommenderClient(settings.recommender_url)
    app.state.catalog = CatalogClient(settings.catalog_url)
    app.state.users_ratings = UsersRatingsClient(settings.users_ratings_url)
    if settings.e2e_fakes:
        app.state.explainer, app.state.chat = E2eExplainer(), E2eChat()
    else:
        app.state.explainer = BedrockExplainer(settings.explain_model, settings.aws_region)
        app.state.chat = BedrockChat(settings.agent_model, settings.aws_region)
    app.state.tracer = make_tracer(
        settings.langfuse_public_key,
        settings.langfuse_secret_key,
        settings.langfuse_host,
        settings.langfuse_environment,
    )
    return app
