"""TTS Providers (zero-key Edge-TTS default, IndexTTS-2, ElevenLabs, Fish Audio, OpenAI) + ffmpeg normalization."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import edge_tts
import httpx

from anchorlive.config import find_ffmpeg_binary
from .base import MediaResult, ProviderError, TTSProvider


def audio_postprocess(raw_audio: Path, out_wav: Path) -> Path:
    """Trim leading/trailing silence, denoise lightly, and normalize to -16 LUFS."""
    ffmpeg = find_ffmpeg_binary("ffmpeg")
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(raw_audio),
            "-af",
            (
                "aresample=24000,aformat=sample_fmts=fltp:channel_layouts=mono,"
                "silenceremove=start_periods=1:start_duration=0.03:start_threshold=-45dB,"
                "areverse,silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB,areverse,"
                "loudnorm=I=-16:TP=-1.5:LRA=11"
            ),
            "-ar",
            "24000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ],
        check=True,
    )
    return out_wav


class EdgeTTSProvider(TTSProvider):
    """Free zero-key Microsoft Edge TTS provider."""

    name = "edge_tts"

    def __init__(self, default_voice: str = "zh-CN-XiaoxiaoNeural") -> None:
        self.default_voice = default_voice or "zh-CN-XiaoxiaoNeural"

    async def synthesize(
        self,
        *,
        text: str,
        output_path: Path,
        voice: str = "",
        ref_audio_path: Path | None = None,
        emo_audio_path: Path | None = None,
    ) -> MediaResult:
        t0 = time.perf_counter()
        use_voice = voice or self.default_voice
        raw_mp3 = output_path.with_suffix(".raw.mp3")
        raw_mp3.parent.mkdir(parents=True, exist_ok=True)
        try:
            comm = edge_tts.Communicate(text=text, voice=use_voice)
            await comm.save(str(raw_mp3))
            if output_path.suffix.lower() == ".wav":
                audio_postprocess(raw_mp3, output_path)
            else:
                raw_mp3.replace(output_path)
        finally:
            raw_mp3.unlink(missing_ok=True)
        return MediaResult(
            path=output_path,
            provider="edge_tts",
            model=use_voice,
            cost_usd=0.0,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )


class IndexTTS2FalProvider(TTSProvider):
    """Dual-reference voice cloning via fal-ai/index-tts-2/text-to-speech."""

    name = "indextts2"

    def __init__(self, *, api_key: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self._transport = transport

    async def synthesize(
        self,
        *,
        text: str,
        output_path: Path,
        voice: str = "",
        ref_audio_path: Path | None = None,
        emo_audio_path: Path | None = None,
    ) -> MediaResult:
        if not self.api_key:
            raise ProviderError("FAL_KEY is required for IndexTTS-2.", provider="indextts2")
        if ref_audio_path is None:
            raise ProviderError("ref_audio_path is required for IndexTTS-2.", provider="indextts2")
        from .fal_provider import FalClientMixin

        t0 = time.perf_counter()
        uploader = FalClientMixin(self.api_key, transport=self._transport)
        spk_url = await uploader.upload_media(ref_audio_path)
        emo_url = await uploader.upload_media(emo_audio_path or ref_audio_path)
        async with httpx.AsyncClient(timeout=65.0, transport=self._transport) as client:
            resp = await client.post(
                "https://fal.run/fal-ai/index-tts-2/text-to-speech",
                headers={"Authorization": f"Key {self.api_key}", "Content-Type": "application/json"},
                json={"prompt": text, "audio_url": spk_url, "emotional_audio_url": emo_url, "strength": 0.28},
            )
            if resp.status_code >= 400:
                raise ProviderError(f"IndexTTS-2 error {resp.status_code}: {resp.text[:300]}", provider="indextts2")
            audio_url = str((resp.json().get("audio") or {}).get("url") or "")
            dl = await client.get(audio_url, follow_redirects=True)
            dl.raise_for_status()
        raw = output_path.with_suffix(".raw.bin")
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(dl.content)
        try:
            audio_postprocess(raw, output_path)
        finally:
            raw.unlink(missing_ok=True)
        return MediaResult(
            path=output_path,
            remote_url=audio_url,
            provider="indextts2",
            model="fal-ai/index-tts-2",
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )


class ElevenLabsTTSProvider(TTSProvider):
    name = "elevenlabs"

    def __init__(self, *, api_key: str, default_voice: str = "", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self.default_voice = default_voice or "21m00Tcm4TlvDq8ikWAM"
        self._transport = transport

    async def synthesize(
        self,
        *,
        text: str,
        output_path: Path,
        voice: str = "",
        ref_audio_path: Path | None = None,
        emo_audio_path: Path | None = None,
    ) -> MediaResult:
        if not self.api_key:
            raise ProviderError("ELEVENLABS_API_KEY is not configured.", provider="elevenlabs")
        t0 = time.perf_counter()
        vid = voice or self.default_voice
        async with httpx.AsyncClient(timeout=45.0, transport=self._transport) as client:
            resp = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{vid}",
                headers={"xi-api-key": self.api_key, "Content-Type": "application/json"},
                json={"text": text, "model_id": "eleven_multilingual_v2"},
            )
            if resp.status_code >= 400:
                raise ProviderError(f"ElevenLabs error {resp.status_code}: {resp.text[:300]}", provider="elevenlabs")
        raw = output_path.with_suffix(".raw.mp3")
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(resp.content)
        try:
            audio_postprocess(raw, output_path)
        finally:
            raw.unlink(missing_ok=True)
        return MediaResult(
            path=output_path,
            provider="elevenlabs",
            model="eleven_multilingual_v2",
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )


class FishAudioTTSProvider(TTSProvider):
    name = "fish"

    def __init__(self, *, api_key: str, default_voice: str = "", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self.default_voice = default_voice
        self._transport = transport

    async def synthesize(
        self,
        *,
        text: str,
        output_path: Path,
        voice: str = "",
        ref_audio_path: Path | None = None,
        emo_audio_path: Path | None = None,
    ) -> MediaResult:
        if not self.api_key:
            raise ProviderError("FISH_API_KEY is not configured.", provider="fish")
        t0 = time.perf_counter()
        payload = {"text": text, "format": "wav"}
        if voice or self.default_voice:
            payload["reference_id"] = voice or self.default_voice
        async with httpx.AsyncClient(timeout=45.0, transport=self._transport) as client:
            resp = await client.post(
                "https://api.fish.audio/v1/tts",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            if resp.status_code >= 400:
                raise ProviderError(f"Fish Audio error {resp.status_code}: {resp.text[:300]}", provider="fish")
        raw = output_path.with_suffix(".raw.wav")
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(resp.content)
        try:
            audio_postprocess(raw, output_path)
        finally:
            raw.unlink(missing_ok=True)
        return MediaResult(
            path=output_path,
            provider="fish",
            model="fish-speech-1.5",
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )


class OpenAITTSProvider(TTSProvider):
    name = "openai"

    def __init__(self, *, api_key: str, default_voice: str = "nova", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self.default_voice = default_voice or "nova"
        self._transport = transport

    async def synthesize(
        self,
        *,
        text: str,
        output_path: Path,
        voice: str = "",
        ref_audio_path: Path | None = None,
        emo_audio_path: Path | None = None,
    ) -> MediaResult:
        if not self.api_key:
            raise ProviderError("OPENAI_API_KEY is not configured.", provider="openai")
        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=45.0, transport=self._transport) as client:
            resp = await client.post(
                "https://api.openai.com/v1/audio/speech",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json={"model": "gpt-4o-mini-tts", "voice": voice or self.default_voice, "input": text},
            )
            if resp.status_code >= 400:
                raise ProviderError(f"OpenAI TTS error {resp.status_code}: {resp.text[:300]}", provider="openai")
        raw = output_path.with_suffix(".raw.mp3")
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(resp.content)
        try:
            audio_postprocess(raw, output_path)
        finally:
            raw.unlink(missing_ok=True)
        return MediaResult(
            path=output_path,
            provider="openai",
            model="gpt-4o-mini-tts",
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )
