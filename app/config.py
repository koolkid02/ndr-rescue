"""Settings from the environment. Nothing secret has a default; keys live in .env, never in code."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    eval_hooks_enabled: bool = False
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    # HMAC key for phone hashes. Empty means a random per-process key: opt-outs then only
    # hold until a restart, so set it in any real deployment.
    phone_hash_key: str = ""
    db_path: str = ":memory:"
    raw_retention_days: int = 30  # to agree with Dellivery

    @classmethod
    def from_env(cls) -> Settings:
        e = os.environ
        return cls(
            eval_hooks_enabled=e.get("EVAL_HOOKS_ENABLED", "false").lower() in ("1", "true", "yes"),
            tms_base_url=e.get("TMS_BASE_URL", cls.tms_base_url),
            phone_hash_key=e.get("PHONE_HASH_KEY", ""),
            db_path=e.get("DB_PATH", ":memory:"),
            raw_retention_days=int(e.get("RAW_TEXT_RETENTION_DAYS", "30")),
        )
