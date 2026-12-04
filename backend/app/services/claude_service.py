"""Claude runtime integration - the ONLY LLM provider used by this application.

* API key and model come from environment variables (ANTHROPIC_API_KEY, CLAUDE_MODEL).
* Structured outputs: responses are parsed and validated against Pydantic schemas.
* Timeouts, bounded retries, refusal handling and typed error handling.
* Logs request metadata and token usage - never prompt contents or secrets.
* When unavailable, callers fall back to deterministic DEMO mode and label results accordingly.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings

log = logging.getLogger("sentinel.claude")
T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeUnavailable(RuntimeError):
    """Claude is not configured or the call failed in a way the caller should degrade from."""


@dataclass
class ClaudeResult:
    output: BaseModel
    model: str
    usage: dict[str, int]
    latency_ms: int


class ClaudeService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._client = None

    @property
    def enabled(self) -> bool:
        return self.settings.effective_ai_mode == "claude"

    @property
    def model(self) -> str:
        return self.settings.claude_model

    def _get_client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(
                api_key=self.settings.anthropic_api_key,
                timeout=self.settings.claude_timeout_seconds,
                max_retries=self.settings.claude_max_retries,
            )
        return self._client

    def structured(self, *, system: str, user: str, schema: type[T], purpose: str, max_tokens: int | None = None) -> ClaudeResult:
        """Call Claude and return a schema-validated object. Raises ClaudeUnavailable on any failure."""
        if not self.enabled:
            raise ClaudeUnavailable("Claude runtime access is not configured (demo mode).")
        import anthropic

        client = self._get_client()
        kwargs = dict(
            model=self.settings.claude_model,
            max_tokens=max_tokens or self.settings.claude_max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
            output_config={"effort": self.settings.claude_effort},
        )
        use_fallback = self.settings.claude_enable_server_fallback
        started = time.monotonic()
        for attempt in (1, 2):
            try:
                if use_fallback:
                    response = client.messages.parse(**kwargs, extra_headers={"anthropic-beta": FALLBACK_BETA},
                                                     extra_body={"fallbacks": "default"})
                else:
                    response = client.messages.parse(**kwargs)
                break
            except anthropic.BadRequestError as exc:
                if use_fallback and attempt == 1:
                    log.warning("claude purpose=%s fallback parameter rejected; retrying without it", purpose)
                    use_fallback = False
                    continue
                log.error("claude purpose=%s bad request status=%s", purpose, exc.status_code)
                raise ClaudeUnavailable("Claude rejected the request.") from None
            except anthropic.AuthenticationError:
                log.error("claude purpose=%s authentication failed (check ANTHROPIC_API_KEY)", purpose)
                raise ClaudeUnavailable("Claude authentication failed.") from None
            except anthropic.PermissionDeniedError:
                log.error("claude purpose=%s permission denied", purpose)
                raise ClaudeUnavailable("Claude API key lacks permission.") from None
            except anthropic.NotFoundError:
                log.error("claude purpose=%s model not found: %s", purpose, self.settings.claude_model)
                raise ClaudeUnavailable("Configured Claude model was not found.") from None
            except anthropic.RateLimitError:
                log.warning("claude purpose=%s rate limited", purpose)
                raise ClaudeUnavailable("Claude rate limit reached.") from None
            except anthropic.APIStatusError as exc:
                log.error("claude purpose=%s api status=%s", purpose, exc.status_code)
                raise ClaudeUnavailable("Claude API error.") from None
            except anthropic.APIConnectionError:
                log.error("claude purpose=%s connection/timeout error", purpose)
                raise ClaudeUnavailable("Could not reach Claude.") from None
            except (ValidationError, ValueError) as exc:
                log.error("claude purpose=%s structured output failed validation: %s", purpose, type(exc).__name__)
                raise ClaudeUnavailable("Claude returned output that failed schema validation.") from None

        latency = int((time.monotonic() - started) * 1000)
        usage = {}
        if getattr(response, "usage", None) is not None:
            usage = {"input_tokens": int(response.usage.input_tokens or 0), "output_tokens": int(response.usage.output_tokens or 0)}
        log.info("claude purpose=%s model=%s stop=%s latency_ms=%d usage=%s", purpose, response.model, response.stop_reason, latency, usage)
        if response.stop_reason == "refusal":
            raise ClaudeUnavailable("Claude declined this request.")
        if response.stop_reason == "max_tokens":
            raise ClaudeUnavailable("Claude response was truncated.")
        parsed = getattr(response, "parsed_output", None)
        if parsed is None:
            raise ClaudeUnavailable("Claude returned no structured output.")
        try:
            parsed = schema.model_validate(parsed.model_dump() if isinstance(parsed, BaseModel) else parsed)
        except ValidationError:
            raise ClaudeUnavailable("Claude output failed validation.") from None
        return ClaudeResult(output=parsed, model=response.model, usage=usage, latency_ms=latency)


_service: ClaudeService | None = None


def get_claude_service() -> ClaudeService:
    global _service
    if _service is None:
        _service = ClaudeService()
    return _service


def set_claude_service(service: ClaudeService | None) -> None:
    """Test hook: inject a fake service."""
    global _service
    _service = service
