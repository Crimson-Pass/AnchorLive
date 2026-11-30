"""Configuration loader, path resolution, and binary discovery for AnchorLive."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


def get_repo_root() -> Path:
    """Return the repository root directory containing templates/ and web/."""
    env_root = os.environ.get("ANCHORLIVE_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


def _binary_works(candidate: str) -> bool:
    if not candidate:
        return False
    try:
        proc = subprocess.run(
            [candidate, "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def find_ffmpeg_binary(name: str = "ffmpeg") -> str:
    """Locate a working ffmpeg or ffprobe binary without hardcoding user-specific paths."""
    env_var = f"{name.upper()}_BIN"
    candidates: list[str] = []
    if os.environ.get(env_var):
        candidates.append(os.environ[env_var].strip())
    which_hit = shutil.which(name)
    if which_hit:
        candidates.append(which_hit)
    for sys_dir in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        p = str(Path(sys_dir) / name)
        if p not in candidates:
            candidates.append(p)
    for cand in candidates:
        if _binary_works(cand):
            return cand
    raise RuntimeError(
        f"Working `{name}` binary not found. Please install ffmpeg/ffprobe or set {env_var}."
    )


class ImageProviderConfig(BaseModel):
    provider: str = "fablun"
    model: str = "flux-3"
    api_key: str = ""
    base_url: str = "https://fablun.com"
    workflow: str = ""


class VideoProviderConfig(BaseModel):
    provider: str = "fablun"
    model: str = "h3-pro"
    api_key: str = ""
    base_url: str = "https://fablun.com"
    resolution: str = "480p"
    workflow: str = ""


class LLMProviderConfig(BaseModel):
    provider: str = "openai_compat"
    model: str = "deepseek-chat"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    timeout_sec: float = 7.0


class TTSProviderConfig(BaseModel):
    provider: str = "edge_tts"
    voice: str = "zh-CN-XiaoxiaoNeural"
    api_key: str = ""
    base_url: str = ""
    ref_audio_path: str = ""
    emo_audio_path: str = ""


class ProvidersConfig(BaseModel):
    image: ImageProviderConfig = Field(default_factory=ImageProviderConfig)
    video: VideoProviderConfig = Field(default_factory=VideoProviderConfig)
    llm: LLMProviderConfig = Field(default_factory=LLMProviderConfig)
    tts: TTSProviderConfig = Field(default_factory=TTSProviderConfig)


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8780
    default_pack: str = "demo-midnight-linxi"


class LiveConfig(BaseModel):
    warmup_interval_sec: int = 28
    max_queue_size: int = 20
    auto_fallback_to_demo_reply: bool = True


class ObsConfig(BaseModel):
    default_skin: str = "obs_clean"
    show_subtitles: bool = True


class AnchorLiveConfig(BaseModel):
    server: ServerConfig = Field(default_factory=ServerConfig)
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    live: LiveConfig = Field(default_factory=LiveConfig)
    obs: ObsConfig = Field(default_factory=ObsConfig)


def discover_fablun_cli_key() -> str:
    """Read Fablun API key from ~/.config/fablun/config.json if logged in via `npx fablun login`."""
    cli_cfg = Path.home() / ".config" / "fablun" / "config.json"
    if not cli_cfg.is_file():
        return ""
    try:
        data = json.loads(cli_cfg.read_text(encoding="utf-8"))
        for k in ("apiKey", "api_key", "key", "token"):
            val = str(data.get(k) or "").strip()
            if val:
                return val
    except Exception:
        return ""
    return ""


def resolve_secret(explicit: str, env_names: tuple[str, ...], *, check_fablun_cli: bool = False) -> str:
    """Resolve an API key from env vars -> explicit config -> optional Fablun CLI store."""
    for env_name in env_names:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    if explicit and explicit.strip():
        return explicit.strip()
    if check_fablun_cli:
        return discover_fablun_cli_key()
    return ""


def load_config(config_path: Path | None = None) -> AnchorLiveConfig:
    """Load config.yaml (or fallback to defaults) and overlay environment secrets."""
    root = get_repo_root()
    path = config_path or (root / "config.yaml")
    raw: dict[str, Any] = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            raw = loaded
    cfg = AnchorLiveConfig.model_validate(raw)

    # Overlay non-secret overrides if provided
    if os.environ.get("ANCHORLIVE_HOST"):
        cfg.server.host = os.environ["ANCHORLIVE_HOST"].strip()
    if os.environ.get("ANCHORLIVE_PORT"):
        cfg.server.port = int(os.environ["ANCHORLIVE_PORT"].strip())
    if os.environ.get("FABLUN_BASE_URL"):
        base = os.environ["FABLUN_BASE_URL"].strip().rstrip("/")
        if cfg.providers.image.provider == "fablun":
            cfg.providers.image.base_url = base
        if cfg.providers.video.provider == "fablun":
            cfg.providers.video.base_url = base
    return cfg


def save_config(cfg: AnchorLiveConfig, config_path: Path | None = None) -> Path:
    """Persist configuration safely to config.yaml."""
    root = get_repo_root()
    path = config_path or (root / "config.yaml")
    data = cfg.model_dump()
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def mask_secret(secret: str) -> str:
    """Return a masked preview of an API key without exposing sensitive characters."""
    s = (secret or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}...{s[-4:]}"
