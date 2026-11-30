"""BYO HTTP adapters for WaveSpeed, Kling, MiniMax, and Vidu video APIs."""
from __future__ import annotations

import asyncio
import base64
import time
from pathlib import Path

import httpx

from .base import MediaResult, ProviderError, VideoProvider


def _b64_uri(ref: Path | str) -> str:
    if isinstance(ref, str) and ref.startswith(("http://", "https://", "data:")):
        return ref
    p = Path(ref)
    return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode("ascii")


class WaveSpeedVideoProvider(VideoProvider):
    name = "wavespeed"

    def __init__(self, *, api_key: str, model: str = "wavespeed-ai/wan-2.2/i2v-720p", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self.model = model or "wavespeed-ai/wan-2.2/i2v-720p"
        self._transport = transport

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
        if not self.api_key:
            raise ProviderError("WAVESPEED_API_KEY is not configured.", provider="wavespeed")
        t0 = time.perf_counter()
        payload: dict = {
            "prompt": prompt,
            "image": _b64_uri(first_frame),
            "duration": int(round(duration_sec)),
            "size": "720*1280" if ratio == "9:16" else "1280*720",
        }
        if last_frame is not None:
            payload["last_image"] = _b64_uri(last_frame)

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=120.0, transport=self._transport) as client:
            resp = await client.post(f"https://api.wavespeed.ai/api/v3/{self.model}", headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"WaveSpeed error {resp.status_code}: {resp.text[:300]}", provider="wavespeed")
            data = resp.json().get("data") or resp.json()
            pred_id = data.get("id")
            if not pred_id:
                raise ProviderError(f"WaveSpeed response missing id: {data}", provider="wavespeed")
            while True:
                await asyncio.sleep(2.0)
                poll = await client.get(f"https://api.wavespeed.ai/api/v3/predictions/{pred_id}/result", headers=headers)
                poll.raise_for_status()
                pdata = poll.json().get("data") or poll.json()
                st = str(pdata.get("status") or "").lower()
                if st == "completed":
                    vid_url = str((pdata.get("outputs") or [""])[0])
                    dl = await client.get(vid_url, follow_redirects=True)
                    dl.raise_for_status()
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(dl.content)
                    return MediaResult(
                        path=output_path,
                        remote_url=vid_url,
                        provider="wavespeed",
                        model=self.model,
                        task_id=str(pred_id),
                        elapsed_sec=round(time.perf_counter() - t0, 3),
                    )
                if st == "failed":
                    raise ProviderError(f"WaveSpeed job failed: {pdata}", provider="wavespeed")


class MiniMaxVideoProvider(VideoProvider):
    name = "minimax"

    def __init__(self, *, api_key: str, model: str = "MiniMax-Hailuo-2.3", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self.model = model or "MiniMax-Hailuo-2.3"
        self._transport = transport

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
        if not self.api_key:
            raise ProviderError("MINIMAX_API_KEY is not configured.", provider="minimax")
        t0 = time.perf_counter()
        payload: dict = {
            "model": self.model,
            "prompt": prompt,
            "first_frame_image": _b64_uri(first_frame),
            "duration": int(round(duration_sec)),
            "resolution": "768P" if resolution.lower() in {"720p", "768p"} else resolution.upper(),
        }
        if last_frame is not None:
            payload["last_frame_image"] = _b64_uri(last_frame)
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=120.0, transport=self._transport) as client:
            resp = await client.post("https://api.minimax.io/v1/video_generation", headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"MiniMax error {resp.status_code}: {resp.text[:300]}", provider="minimax")
            task_id = str(resp.json().get("task_id") or "")
            if not task_id:
                raise ProviderError(f"MiniMax missing task_id: {resp.text[:200]}", provider="minimax")
            while True:
                await asyncio.sleep(2.0)
                poll = await client.get(f"https://api.minimax.io/v1/query/video_generation?task_id={task_id}", headers=headers)
                poll.raise_for_status()
                pdata = poll.json()
                st = str(pdata.get("status") or "")
                if st == "Success":
                    file_id = pdata.get("file_id")
                    fmeta = await client.get(f"https://api.minimax.io/v1/files/retrieve?file_id={file_id}", headers=headers)
                    fmeta.raise_for_status()
                    vid_url = str((fmeta.json().get("file") or {}).get("download_url") or "")
                    dl = await client.get(vid_url, follow_redirects=True)
                    dl.raise_for_status()
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(dl.content)
                    return MediaResult(
                        path=output_path,
                        remote_url=vid_url,
                        provider="minimax",
                        model=self.model,
                        task_id=task_id,
                        elapsed_sec=round(time.perf_counter() - t0, 3),
                    )
                if st in {"Fail", "Failed"}:
                    raise ProviderError(f"MiniMax failed: {pdata}", provider="minimax")


class KlingVideoProvider(VideoProvider):
    name = "kling"

    def __init__(self, *, api_key: str, model: str = "kling-v2-master", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self.model = model or "kling-v2-master"
        self._transport = transport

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
        if not self.api_key:
            raise ProviderError("KLING_API_KEY is not configured.", provider="kling")
        t0 = time.perf_counter()
        payload: dict = {
            "model_name": self.model,
            "prompt": prompt,
            "image": _b64_uri(first_frame),
            "duration": "5" if duration_sec <= 5.5 else "10",
            "aspect_ratio": ratio,
        }
        if last_frame is not None:
            payload["image_tail"] = _b64_uri(last_frame)
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=120.0, transport=self._transport) as client:
            resp = await client.post("https://api.klingai.com/v1/videos/image2video", headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"Kling error {resp.status_code}: {resp.text[:300]}", provider="kling")
            task_id = str(((resp.json().get("data") or {}).get("task_id")) or "")
            if not task_id:
                raise ProviderError(f"Kling missing task_id: {resp.text[:200]}", provider="kling")
            while True:
                await asyncio.sleep(2.5)
                poll = await client.get(f"https://api.klingai.com/v1/videos/image2video/{task_id}", headers=headers)
                poll.raise_for_status()
                pdata = poll.json().get("data") or {}
                st = str(pdata.get("task_status") or "").lower()
                if st == "succeed":
                    vid_url = str((((pdata.get("task_result") or {}).get("videos") or [{}])[0]).get("url") or "")
                    dl = await client.get(vid_url, follow_redirects=True)
                    dl.raise_for_status()
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(dl.content)
                    return MediaResult(
                        path=output_path,
                        remote_url=vid_url,
                        provider="kling",
                        model=self.model,
                        task_id=task_id,
                        elapsed_sec=round(time.perf_counter() - t0, 3),
                    )
                if st == "failed":
                    raise ProviderError(f"Kling task failed: {pdata}", provider="kling")


class ViduVideoProvider(VideoProvider):
    name = "vidu"

    def __init__(self, *, api_key: str, model: str = "viduq1", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self.model = model or "viduq1"
        self._transport = transport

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
        if not self.api_key:
            raise ProviderError("VIDU_API_KEY is not configured.", provider="vidu")
        t0 = time.perf_counter()
        images = [_b64_uri(first_frame)]
        endpoint = "img2video"
        if last_frame is not None:
            images.append(_b64_uri(last_frame))
            endpoint = "start-end2video"
        payload = {
            "model": self.model,
            "images": images,
            "prompt": prompt,
            "duration": int(round(duration_sec)),
            "resolution": resolution.lower(),
        }
        headers = {"Authorization": f"Token {self.api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=120.0, transport=self._transport) as client:
            resp = await client.post(f"https://api.vidu.cn/ent/v2/{endpoint}", headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"Vidu error {resp.status_code}: {resp.text[:300]}", provider="vidu")
            task_id = str(resp.json().get("task_id") or "")
            if not task_id:
                raise ProviderError(f"Vidu missing task_id: {resp.text[:200]}", provider="vidu")
            while True:
                await asyncio.sleep(2.0)
                poll = await client.get(f"https://api.vidu.cn/ent/v2/tasks/{task_id}/creations", headers=headers)
                poll.raise_for_status()
                pdata = poll.json()
                st = str(pdata.get("state") or "").lower()
                if st == "success":
                    vid_url = str(((pdata.get("creations") or [{}])[0]).get("url") or "")
                    dl = await client.get(vid_url, follow_redirects=True)
                    dl.raise_for_status()
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(dl.content)
                    return MediaResult(
                        path=output_path,
                        remote_url=vid_url,
                        provider="vidu",
                        model=self.model,
                        task_id=task_id,
                        elapsed_sec=round(time.perf_counter() - t0, 3),
                    )
                if st == "failed":
                    raise ProviderError(f"Vidu task failed: {pdata}", provider="vidu")
