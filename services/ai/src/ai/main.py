from fastapi import FastAPI
from pydantic import Field

from moviepilot_common import Settings, create_base_app, make_engine

from . import explanations
from .clients import CatalogClient, RecommenderClient
from .llm import BedrockExplainer
from .tracing import make_tracer


class AiSettings(Settings):
    # Checks the session cookie that users-ratings issues.
    jwt_secret: str = Field(min_length=32)
    recommender_url: str = "http://recommender:8000"
    catalog_url: str = "http://catalog:8000"
    # Claude on Bedrock. Credentials: AWS_BEARER_TOKEN_BEDROCK, or the AWS credential chain.
    explain_model: str = "anthropic.claude-haiku-4-5"
    aws_region: str = "us-east-1"
    explanations_per_hour: int = Field(default=30, ge=1)
    # Langfuse Cloud. Empty keys turn tracing off.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_environment: str = "local"


def create_app() -> FastAPI:
    settings = AiSettings()
    app = create_base_app("ai", make_engine(settings.database_url), [explanations.router])
    app.state.settings = settings
    app.state.recommender = RecommenderClient(settings.recommender_url)
    app.state.catalog = CatalogClient(settings.catalog_url)
    app.state.explainer = BedrockExplainer(settings.explain_model, settings.aws_region)
    app.state.tracer = make_tracer(
        settings.langfuse_public_key,
        settings.langfuse_secret_key,
        settings.langfuse_host,
        settings.langfuse_environment,
    )
    return app
