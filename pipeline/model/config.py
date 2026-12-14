"""The model configuration — the one file that names the models and the gateway.

Every model call in the pipeline resolves its endpoint and model name here, so
a model change is one edit, and no call site carries a stale alias. The endpoint
is the Cloudflare AI Gateway's OpenAI-compatible interface: `OPENAI_BASE_URL`
(the gateway's `/compat` URL, set in `.env`) and `OPENAI_API_KEY` (the gateway
token, set in the shell — see `scripts/model-env.sh` and
`skill://cloudflare-ai-gateway`).

The aliases are the gateway's own routing names, not provider-specific ids:
`dynamic/fallback2` is the gateway's route for both the chat default and the
vision reads (it resolves to a model that accepts images), and
`deepseek/deepseek-v4-flash` is the provider-qualified id the boundary call
asks for (the gateway requires `<provider>/<model>`).
"""

from __future__ import annotations

import os


class ModelConfig:
    """Every model call's endpoint and model alias — the one place they are
    written."""

    # the endpoint: the Cloudflare AI Gateway's OpenAI-compatible URL, from the
    # environment the operator sources (`.env` + scripts/model-env.sh)
    GATEWAY_VAR = "OPENAI_BASE_URL"
    GATEWAY_BASE_URL: str = os.environ.get(GATEWAY_VAR, "")

    # the model aliases — the ONE place they are written
    # classify, orient, printed and structured reads: the same gateway route as
    # the chat default, which is the one that serves images without a separate
    # provider limit
    VISION_MODEL = "dynamic/fallback2"
    CHAT_MODEL = "dynamic/fallback2"  # the general chat default
    BOUNDARY_MODEL = "deepseek/deepseek-v4-flash"  # the document-boundary judgment
