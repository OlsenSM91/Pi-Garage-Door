"""Application settings loaded from environment variables (.env)."""
import os
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    rp_id: str
    rp_origin: str
    trusted_proxy_ips: frozenset[str]
    discord_webhook_url: str | None = None
    bootstrap_username: str | None = None
    bootstrap_password: str | None = None
    rp_name: str = "Garage Control"
    db_path: str = "garage.db"
    camera_device: str = "/dev/video0"
    camera_size: str = "1280x720"
    camera_fps: int = 10
    camera_quality: int = 8  # ffmpeg -q:v (2 best .. 31 smallest); 0 = pass camera JPEGs through
    alert_photo_delay: float = 15.0  # seconds after a button press before the "activated" photo


def resolve_path(path: str, base: str) -> str:
    """Relative paths are anchored at `base` (the app directory), not the cwd."""
    return path if os.path.isabs(path) else os.path.join(base, path)


def _get(env: Mapping[str, str], key: str) -> str | None:
    value = env.get(key)
    if value is None:
        return None
    value = value.strip()
    return value or None


def load_settings(env: Mapping[str, str]) -> Settings:
    rp_id = _get(env, "RP_ID")
    if not rp_id:
        raise ValueError("Missing required environment variable: RP_ID (e.g. garage.example.com)")
    proxies = _get(env, "TRUSTED_PROXY_IPS") or "10.0.0.160"
    return Settings(
        rp_id=rp_id,
        rp_origin=_get(env, "RP_ORIGIN") or f"https://{rp_id}",
        trusted_proxy_ips=frozenset(p.strip() for p in proxies.split(",") if p.strip()),
        discord_webhook_url=_get(env, "DISCORD_WEBHOOK_URL"),
        bootstrap_username=_get(env, "USERNAME"),
        bootstrap_password=_get(env, "PASSWORD"),
        db_path=_get(env, "DB_PATH") or "garage.db",
        camera_device=_get(env, "CAMERA_DEVICE") or "/dev/video0",
        camera_size=_get(env, "CAMERA_SIZE") or "1280x720",
        camera_fps=int(_get(env, "CAMERA_FPS") or 10),
        camera_quality=int(_get(env, "CAMERA_QUALITY") or 8),
        alert_photo_delay=float(_get(env, "ALERT_PHOTO_DELAY") or 15),
    )
