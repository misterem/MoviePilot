"""The v2 model file: which one is loaded, and which methods it makes available.

The file is made offline by the training command (`python -m recommender.train`). Locally it is
in data/models; on EC2, boot and deploy copy it from S3. Without it, or if it cannot be read,
the recommender works as v1 and the "collaborative" method answers 503 model_missing.
"""

import logging
import os

from .mf import Model, load_model
from .models import METHODS, Method

logger = logging.getLogger(__name__)

DEFAULT_PATH = "/models/collaborative.npz"

# (path, model): read once per path, and again only by `reload_model` at start-up.
_loaded: tuple[str, Model | None] | None = None


def model_path() -> str:
    return os.environ.get("MODEL_PATH") or DEFAULT_PATH


def current_model() -> Model | None:
    """The loaded model; None if there is none. A new file is used only after a restart: the
    start-up then rebuilds the lists, so the default method never moves to a model whose lists
    are not there yet."""
    if _loaded is None or _loaded[0] != model_path():
        return reload_model()
    return _loaded[1]


def reload_model() -> Model | None:
    """Reads the model file; the recommender calls this when it starts."""
    global _loaded
    path = model_path()
    model = load_model(path)
    if model is not None:
        logger.info("loaded model %s (%d movies)", model.version, len(model.tmdb_ids))
    else:
        logger.warning("no usable model at %s: the collaborative method is off", path)
    _loaded = (path, model)  # One assignment, so other threads see all or none.
    return model


def available_methods() -> tuple[Method, ...]:
    if current_model() is None:
        return tuple(m for m in METHODS if m != "collaborative")
    return METHODS


def default_method() -> Method:
    """The best method available: collaborative while its model is loaded, else predicted."""
    return available_methods()[0]
