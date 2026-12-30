import os

import pytest

os.environ.setdefault("WATSON_CREDENTIAL_BACKEND", "memory")


@pytest.fixture(autouse=True)
def _reset_local_ai_runtime():
    yield
    try:
        from watson.services.ai.inference import reset_inference_state
        from watson.services.ai.pipeline import reset_model_list_cache

        reset_inference_state()
        reset_model_list_cache()
    except ImportError:
        return
