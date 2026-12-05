"""Azure AI Foundry providers. All calls go to one Foundry resource (AZURE_AI_ENDPOINT).

* Claude deployments  -> Anthropic Messages API at  <endpoint>/anthropic/      (anthropic library)
* GPT / other Azure-sold chat models, and embeddings
                      -> OpenAI v1 API at           <endpoint>/openai/v1/      (openai library)

The `model` sent in every request is the Foundry *deployment name*.
The libraries' own retries are switched off (max_retries=0): the gateway retries, so the rules
are the same for every provider and are tested in one place.
"""

from __future__ import annotations

import logging
from typing import Any

from app.ai.errors import AIError, classify_exception
from app.ai.types import ChatCall, ProviderEmbeddings, ProviderReply

logger = logging.getLogger("app.ai.foundry")

SETUP_HINT = "run scripts\\setup.ps1 to install it"


def openai_base_url(endpoint: str) -> str:
    return endpoint.rstrip("/") + "/openai/v1/"


def anthropic_base_url(endpoint: str) -> str:
    return endpoint.rstrip("/") + "/anthropic/"


def _usage_value(usage: Any, *names: str) -> int:
    for name in names:
        value = getattr(usage, name, None)
        if isinstance(value, int):
            return value
    return 0


# ---------------------------------------------------------------------------
# Claude in Foundry (Anthropic Messages API)
# ---------------------------------------------------------------------------
class FoundryAnthropicChat:
    api = "anthropic"

    def __init__(self, endpoint: str, api_key: str, deployment: str, client: Any = None) -> None:
        self.endpoint = endpoint
        self.model = deployment
        self._api_key = api_key
        self._client = client

    def _get_client(self, timeout: float):
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise AIError(
                    "config", f"package 'anthropic' is not installed - {SETUP_HINT}"
                ) from exc
            base_url = anthropic_base_url(self.endpoint)
            foundry_client = getattr(anthropic, "AnthropicFoundry", None)
            if foundry_client is not None:
                self._client = foundry_client(
                    api_key=self._api_key, base_url=base_url, timeout=timeout, max_retries=0
                )
            else:  # older library: the standard client with the Foundry address works too
                self._client = anthropic.Anthropic(
                    api_key=self._api_key, base_url=base_url, timeout=timeout, max_retries=0
                )
        return self._client

    def chat(self, call: ChatCall, timeout: float) -> ProviderReply:
        client = self._get_client(timeout)
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": call.max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in call.messages],
        }
        if call.system:
            params["system"] = call.system
        if call.temperature is not None:
            params["temperature"] = call.temperature
        try:
            response = client.messages.create(**params, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - every library error becomes an AIError
            raise classify_exception(exc) from exc
        text = "".join(
            getattr(block, "text", "")
            for block in (response.content or [])
            if getattr(block, "type", "text") == "text"
        )
        usage = getattr(response, "usage", None)
        return ProviderReply(
            text=text,
            tokens_in=_usage_value(usage, "input_tokens"),
            tokens_out=_usage_value(usage, "output_tokens"),
            model=self.model,
            stop_reason=getattr(response, "stop_reason", None),
        )


# ---------------------------------------------------------------------------
# OpenAI v1 API (GPT and other Azure-sold models, embeddings)
# ---------------------------------------------------------------------------
def _openai_client(endpoint: str, api_key: str, timeout: float):
    try:
        import openai
    except ImportError as exc:
        raise AIError("config", f"package 'openai' is not installed - {SETUP_HINT}") from exc
    return openai.OpenAI(
        base_url=openai_base_url(endpoint), api_key=api_key, timeout=timeout, max_retries=0
    )


class FoundryOpenAIChat:
    api = "openai"

    def __init__(self, endpoint: str, api_key: str, deployment: str, client: Any = None) -> None:
        self.endpoint = endpoint
        self.model = deployment
        self._api_key = api_key
        self._client = client
        # Newer models need max_completion_tokens; some older or partner models only know
        # max_tokens. We start with the new name and switch once if the deployment rejects it.
        self._token_param = "max_completion_tokens"

    def chat(self, call: ChatCall, timeout: float) -> ProviderReply:
        if self._client is None:
            self._client = _openai_client(self.endpoint, self._api_key, timeout)
        messages: list[dict[str, str]] = []
        if call.system:
            messages.append({"role": "system", "content": call.system})
        messages += [{"role": m.role, "content": m.content} for m in call.messages]
        params: dict[str, Any] = {"model": self.model, "messages": messages}
        if call.temperature is not None:
            params["temperature"] = call.temperature
        # JSON is requested through the instructions, not response_format: not every model
        # deployed in Foundry supports response_format, and the gateway validates the answer.
        try:
            response = self._create(params, call.max_tokens, timeout)
        except AIError as error:
            other = "max_tokens" if self._token_param == "max_completion_tokens" else None
            if (
                error.kind == "bad_request"
                and other
                and getattr(error, "token_param_rejected", False)
            ):
                self._token_param = other
                response = self._create(params, call.max_tokens, timeout)
            else:
                raise
        choice = response.choices[0]
        usage = getattr(response, "usage", None)
        return ProviderReply(
            text=getattr(choice.message, "content", None) or "",
            tokens_in=_usage_value(usage, "prompt_tokens"),
            tokens_out=_usage_value(usage, "completion_tokens"),
            model=self.model,
            stop_reason=getattr(choice, "finish_reason", None),
        )

    def _create(self, params: dict[str, Any], max_tokens: int, timeout: float):
        try:
            return self._client.chat.completions.create(
                **params, **{self._token_param: max_tokens}, timeout=timeout
            )
        except Exception as exc:  # noqa: BLE001
            error = classify_exception(exc)
            error.token_param_rejected = self._token_param in str(exc)
            raise error from exc


class FoundryOpenAIEmbed:
    api = "openai"

    def __init__(self, endpoint: str, api_key: str, deployment: str, client: Any = None) -> None:
        self.endpoint = endpoint
        self.model = deployment
        self._api_key = api_key
        self._client = client

    def embed(self, texts: list[str], dimensions: int, timeout: float) -> ProviderEmbeddings:
        if self._client is None:
            self._client = _openai_client(self.endpoint, self._api_key, timeout)
        try:
            response = self._client.embeddings.create(
                model=self.model, input=texts, dimensions=dimensions, timeout=timeout
            )
        except Exception as exc:  # noqa: BLE001
            raise classify_exception(exc) from exc
        items = sorted(response.data, key=lambda item: getattr(item, "index", 0))
        vectors = [list(item.embedding) for item in items]
        if len(vectors) != len(texts):
            raise AIError("invalid_output", f"expected {len(texts)} vectors, got {len(vectors)}")
        wrong = {len(v) for v in vectors if len(v) != dimensions}
        if wrong:
            raise AIError(
                "invalid_output",
                f"embedding length {sorted(wrong)} instead of {dimensions}: use a "
                "text-embedding-3-small or text-embedding-3-large deployment",
            )
        usage = getattr(response, "usage", None)
        return ProviderEmbeddings(
            vectors, _usage_value(usage, "prompt_tokens", "total_tokens"), self.model
        )
