import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    api_key: str
    db_path: str
    dry_run: bool
    namespace: str
    allowed_images: tuple[str, ...]
    rollout_timeout: int


def load_settings() -> Settings:
    api_key = os.getenv("API_KEY", "")
    if len(api_key) < 24:
        raise RuntimeError("API_KEY must be set and at least 24 characters long")

    allowed = os.getenv("ALLOWED_IMAGES", "ghcr.io/,docker.io/library/,docker.io/nginxinc/")
    return Settings(
        api_key=api_key,
        db_path=os.getenv("DB_PATH", "pulsedeploy.db"),
        # Safe default: nothing touches a cluster unless you turn this off.
        dry_run=os.getenv("DRY_RUN", "true").lower() != "false",
        namespace=os.getenv("TARGET_NAMESPACE", "pulsedeploy-apps"),
        # Keep the trailing slash, so "ghcr.io/me/" cannot match "ghcr.io/me-evil/".
        allowed_images=tuple(p.strip() for p in allowed.split(",") if p.strip().endswith("/")),
        rollout_timeout=int(os.getenv("ROLLOUT_TIMEOUT", "120")),
    )
