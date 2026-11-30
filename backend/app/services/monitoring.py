"""Optional Langfuse tracing that cannot take down analysis requests."""

import logging
from collections.abc import Callable
from typing import TypeVar

from app.config import settings

logger = logging.getLogger(__name__)
Result = TypeVar("Result")


def trace_model_call(
    name: str,
    question: str,
    call: Callable[[], Result],
    request_id: str | None = None,
) -> Result:
    """Trace task metadata only; never export prompts, answers, or user content."""
    public_key = settings.langfuse_public_key
    secret_key = settings.langfuse_secret_key
    if (
        public_key is None
        or secret_key is None
        or not public_key.get_secret_value()
        or not secret_key.get_secret_value()
    ):
        return call()

    try:
        from langfuse import get_client

        client = get_client(public_key=public_key.get_secret_value())
        observation = client.start_as_current_observation(
            name=name,
            as_type="generation",
            input={"task": name, "request_id": request_id},
            model=settings.llm_model,
        )
        span = observation.__enter__()
    except Exception:
        logger.warning("Langfuse tracing could not be initialized; continuing without it.")
        return call()

    try:
        result = call()
    except BaseException as error:
        try:
            observation.__exit__(type(error), error, error.__traceback__)
        except Exception:
            logger.warning("Langfuse could not close a failed observation.")
        raise

    try:
        observation.__exit__(None, None, None)
    except Exception:
        logger.warning("Langfuse could not finish an observation; continuing with the answer.")
    return result
