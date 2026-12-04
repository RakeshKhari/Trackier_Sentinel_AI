"""Structured-ish logging setup with a filter that masks secrets that slip into log lines."""
from __future__ import annotations

import logging
import re

_SECRET_RE = re.compile(r"(?i)((?:token|secret|api_key|apikey|password|signature)=)([^&\s\"']+)")
_KEY_RE = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")


class SecretMaskingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        masked = _KEY_RE.sub("sk-ant-****", _SECRET_RE.sub(r"\1****", msg))
        if masked != msg:
            record.msg, record.args = masked, ()
        return True


def configure_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if getattr(root, "_sentinel_configured", False):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    handler.addFilter(SecretMaskingFilter())
    root.addHandler(handler)
    root.setLevel(level)
    root._sentinel_configured = True  # type: ignore[attr-defined]
