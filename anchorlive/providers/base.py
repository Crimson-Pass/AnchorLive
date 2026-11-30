"""Abstract base protocols, shared types, and provider factory for AnchorLive."""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from anchorlive.config import AnchorLiveConfig, resolve_secret


class MediaResult(BaseModel):
    path: Path
    remote_url: str = ""
    provider: str
    model: str
    task_id: str = ""
    cost_usd: float | None = None
    elapsed_sec: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProviderError(RuntimeError):
    """Unified provider error with optional topup/action hint."""

    def __init__(self, message: str, *, provider: str = "", status_code: int | None = None, hint: str = "") -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code
        self.hint = hint


class ImageProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def generate_image(
        self,
        *,
        prompt: str,
        output_path: Path,
        width: int,
        height: int,
        ratio: str = "9:16",
        negative_prompt: str = "",
        reference_image: Path | str | None = None,
        seed: int | None = None,
    ) -> MediaResult:
        """Generate or edit an anchor image and save it locally as PNG/JPG."""


class VideoProvider(ABC):
    name: str = "base"
    supports_swap: bool = False

    @abstractmethod
    async def generate_video(
        self,
        *,
        prompt: str,
        first_frame: Path | str,
        last_frame: Path | str | None,
        output_path: Path,
        duration_sec: float = 5.0,
        resolution: str = "720p",
        ratio: str = "9:16",
        generate_audio: bool = False,
        seed: int = -1,
    ) -> MediaResult:
        """Generate a video clip anchored by first_frame (and optional last_frame)."""

    async def swap_video(
        self,
        *,
        source_video: Path | str,
        reference_image: Path | str,
        output_path: Path,
        mode: Literal["character_swap", "preserve_scene"] = "character_swap",
        target: str = "",
        prompt: str = "",
        resolution: str = "720p",
        duration_sec: float = 5.0,
        ratio: str = "9:16",
        generate_audio: bool = False,
    ) -> MediaResult:
        raise ProviderError(
            f"Video provider `{self.name}` does not support native video swap.",
            provider=self.name,
            hint="Use provider `fablun` with model `h3-pro` for zero-prompt Character/Object Swap.",
        )


class LLMProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def generate_reply(
        self,
        *,
        system_prompt: str,
        user_message: str,
        history: list[dict[str, str]] | None = None,
        max_tokens: int = 120,
        temperature: float = 0.7,
    ) -> str:
        """Generate a concise conversational response string."""


class TTSProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def synthesize(
        self,
        *,
        text: str,
        output_path: Path,
        voice: str = "",
        ref_audio_path: Path | None = None,
        emo_audio_path: Path | None = None,
    ) -> MediaResult:
        """Synthesize normalized speech audio to output_path (WAV/MP3)."""


def build_image_provider(cfg: AnchorLiveConfig) -> ImageProvider:
    from .comfyui import ComfyUIImageProvider
    from .fablun import FablunClient, FablunImageProvider
    from .fal_provider import FalImageProvider
    from .gemini_provider import GeminiImageProvider
    from .openai_compat import OpenAIImageProvider

    ic = cfg.providers.image
    p = ic.provider.lower().strip()
    if p == "fablun":
        key = resolve_secret(ic.api_key, ("FABLUN_API_KEY",), check_fablun_cli=True)
        return FablunImageProvider(FablunClient(api_key=key, base_url=ic.base_url), model=ic.model)
    if p == "fal":
        key = resolve_secret(ic.api_key, ("FAL_KEY", "FAL_API_KEY"))
        return FalImageProvider(api_key=key, model=ic.model)
    if p == "openai":
        key = resolve_secret(ic.api_key, ("OPENAI_API_KEY",))
        return OpenAIImageProvider(api_key=key, model=ic.model)
    if p == "gemini":
        key = resolve_secret(ic.api_key, ("GEMINI_API_KEY", "GOOGLE_API_KEY"))
        return GeminiImageProvider(api_key=key, model=ic.model)
    if p == "comfyui":
        return ComfyUIImageProvider(base_url=ic.base_url or "http://127.0.0.1:8188", workflow_path=ic.workflow)
    raise ProviderError(f"Unsupported image provider: {ic.provider}", provider=p)


def build_video_provider(cfg: AnchorLiveConfig) -> VideoProvider:
    from .comfyui import ComfyUIVideoProvider
    from .external_video import KlingVideoProvider, MiniMaxVideoProvider, ViduVideoProvider, WaveSpeedVideoProvider
    from .fablun import FablunClient, FablunVideoProvider
    from .fal_provider import FalVideoProvider
    from .gemini_provider import GeminiVideoProvider

    vc = cfg.providers.video
    p = vc.provider.lower().strip()
    if p == "fablun":
        key = resolve_secret(vc.api_key, ("FABLUN_API_KEY",), check_fablun_cli=True)
        return FablunVideoProvider(FablunClient(api_key=key, base_url=vc.base_url), model=vc.model)
    if p == "fal":
        key = resolve_secret(vc.api_key, ("FAL_KEY", "FAL_API_KEY"))
        return FalVideoProvider(api_key=key, model=vc.model)
    if p == "wavespeed":
        key = resolve_secret(vc.api_key, ("WAVESPEED_API_KEY",))
        return WaveSpeedVideoProvider(api_key=key, model=vc.model)
    if p == "kling":
        key = resolve_secret(vc.api_key, ("KLING_API_KEY",))
        return KlingVideoProvider(api_key=key, model=vc.model)
    if p == "minimax":
        key = resolve_secret(vc.api_key, ("MINIMAX_API_KEY",))
        return MiniMaxVideoProvider(api_key=key, model=vc.model)
    if p == "vidu":
        key = resolve_secret(vc.api_key, ("VIDU_API_KEY",))
        return ViduVideoProvider(api_key=key, model=vc.model)
    if p == "gemini":
        key = resolve_secret(vc.api_key, ("GEMINI_API_KEY", "GOOGLE_API_KEY"))
        return GeminiVideoProvider(api_key=key, model=vc.model)
    if p == "comfyui":
        return ComfyUIVideoProvider(base_url=vc.base_url or "http://127.0.0.1:8188", workflow_path=vc.workflow)
    raise ProviderError(f"Unsupported video provider: {vc.provider}", provider=p)


def build_llm_provider(cfg: AnchorLiveConfig) -> LLMProvider:
    from .gemini_provider import GeminiLLMProvider
    from .openai_compat import OpenAICompatLLMProvider

    lc = cfg.providers.llm
    p = lc.provider.lower().strip()
    if p == "gemini":
        key = resolve_secret(lc.api_key, ("GEMINI_API_KEY", "GOOGLE_API_KEY"))
        return GeminiLLMProvider(api_key=key, model=lc.model, timeout_sec=lc.timeout_sec)
    key = resolve_secret(lc.api_key, ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "LLM_API_KEY"))
    return OpenAICompatLLMProvider(
        api_key=key,
        base_url=lc.base_url,
        model=lc.model,
        timeout_sec=lc.timeout_sec,
    )


def build_tts_provider(cfg: AnchorLiveConfig) -> TTSProvider:
    from .gemini_provider import GeminiTTSProvider
    from .tts import (
        EdgeTTSProvider,
        ElevenLabsTTSProvider,
        FishAudioTTSProvider,
        IndexTTS2FalProvider,
        OpenAITTSProvider,
    )

    tc = cfg.providers.tts
    p = tc.provider.lower().strip()
    if p == "edge_tts":
        return EdgeTTSProvider(default_voice=tc.voice or "zh-CN-XiaoxiaoNeural")
    if p == "indextts2":
        key = resolve_secret(tc.api_key, ("FAL_KEY", "FAL_API_KEY"))
        return IndexTTS2FalProvider(api_key=key)
    if p == "elevenlabs":
        key = resolve_secret(tc.api_key, ("ELEVENLABS_API_KEY",))
        return ElevenLabsTTSProvider(api_key=key, default_voice=tc.voice)
    if p == "fish":
        key = resolve_secret(tc.api_key, ("FISH_API_KEY",))
        return FishAudioTTSProvider(api_key=key, default_voice=tc.voice)
    if p == "openai":
        key = resolve_secret(tc.api_key, ("OPENAI_API_KEY",))
        return OpenAITTSProvider(api_key=key, default_voice=tc.voice or "nova")
    if p == "gemini_tts":
        fallback_key = tc.api_key
        if not fallback_key and cfg.providers.video.provider == "gemini":
            fallback_key = cfg.providers.video.api_key
        if not fallback_key and cfg.providers.llm.provider == "gemini":
            fallback_key = cfg.providers.llm.api_key
        key = resolve_secret(fallback_key, ("GEMINI_API_KEY", "GOOGLE_API_KEY"))
        return GeminiTTSProvider(api_key=key, default_voice=tc.voice or "Aoede")
    raise ProviderError(f"Unsupported TTS provider: {tc.provider}", provider=p)
