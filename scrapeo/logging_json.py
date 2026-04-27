from __future__ import annotations

import json
import logging
import os
import sys
import time
from typing import Any


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        for k, v in getattr(record, "scrapeo_extra", {}).items():
            payload[k] = v
        return json.dumps(payload, ensure_ascii=False)


def maybe_setup_json_logging() -> None:
    if os.environ.get("SCRAPEO_LOG_JSON", "").strip() not in ("1", "true", "yes"):
        return
    root = logging.getLogger()
    root.handlers.clear()
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(JsonLogFormatter())
    root.addHandler(h)
    root.setLevel(logging.INFO)
