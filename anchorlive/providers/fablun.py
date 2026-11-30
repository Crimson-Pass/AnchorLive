"""Native Fablun unified API client, ImageProvider, and VideoProvider (H3 Pro + Router)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import mimetypes
import time
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx

from .base import ImageProvider, MediaResult, ProviderError, VideoProvider

DEFAULT_FABLUN_BASE_URL = "https://fablun.com"
TERMINAL_STATUSES = {"succeeded", "failed", "cancelled", "expired"}
NATIVE_VIDEO_MODELS = {"h3-pro", "h3-standard"}
NATIVE_IMAGE_MODELS = {"h3-image"}

FABLUN_CATALOG_HIGHLIGHTS = [
    {"id": "h3-pro", "kind": "video", "label": "Fablun H3 Pro ($0.025/s 480p · $0.052/s 720p · Swap + First/Last Frame)"},
    {"id": "magi-2", "kind": "video", "label": "MAGI-2 (Sand AI 480B · Native Audio)"},
    {"id": "seedance-2.5", "kind": "video", "label": "Seedance 2.5 (ByteDance)"},
    {"id": "seedance-2.5-flash", "kind": "video", "label": "Seedance 2.5 Flash"},
    {"id": "kling-4.0", "kind": "video", "label": "Kling 4.0 (Kuaishou)"},
    {"id": "veo-3.1", "kind": "video", "label": "Veo 3.1 (Google)"},
    {"id": "gemini-omni-1.2-flash", "kind": "video", "label": "Gemini Omni 1.2 Flash"},
    {"id": "flux-3", "kind": "image", "label": "FLUX 3 (Black Forest Labs)"},
    {"id": "gpt-image-2", "kind": "image", "label": "GPT Image 2 (OpenAI)"},
    {"id": "nano-banana-2.1", "kind": "image", "label": "Nano Banana 2.1 (Google)"},
    {"id": "nano-banana-pro", "kind": "image", "label": "Nano Banana Pro (Google)"},
    {"id": "seedream-5.5", "kind": "image", "label": "Seedream 5.5 (ByteDance)"},
    {"id": "h3-image", "kind": "image", "label": "Fablun H3 Image (Reference Edit + PNG)"},
]


def detect_task_kind(task_id: str) -> Literal["ark", "router", "image"]:
    tid = str(task_id or "").strip()
    if tid.startswith("cgt-"):
        return "ark"
    if tid.startswith("gen_"):
        return "router"
    if tid.startswith("img_"):
        return "image"
    raise ProviderError(
        f"Unrecognized Fablun task ID `{tid}` (expected cgt-, gen_, or img_ prefix).",
        provider="fablun",
    )


def _encode_data_uri(path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(path))
    mime = mime or "image/png"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _h3_image_size(width: int, height: int) -> str:
    if width == height:
        return "1k-square"
    return "1k-portrait" if height > width else "1k-landscape"


class FablunClient:
    """Async HTTP client implementing the official Fablun /api/v3/* contract."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEFAULT_FABLUN_BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or DEFAULT_FABLUN_BASE_URL).strip().rstrip("/").removesuffix("/api/v3")
        self._transport = transport
        self._upload_cache: dict[str, str] = {}

    def _require_key(self) -> None:
        if not self.api_key:
            raise ProviderError(
                "Fablun API key is not configured.",
                provider="fablun",
                hint="Run `npx -y fablun login` (includes $1.00 free H3 Pro credit) or set FABLUN_API_KEY.",
            )

    def _headers(self, *, idempotency_key: str | None = None) -> dict[str, str]:
        self._require_key()
        h = {
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "anchorlive/1.0.0",
        }
        if idempotency_key:
            h["Idempotency-Key"] = idempotency_key
        return h

    def _client(self, timeout: float = 60.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout, transport=self._transport)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        async with self._client(timeout=timeout) as client:
            resp = await client.request(
                method,
                url,
                headers=self._headers(idempotency_key=idempotency_key),
                json=json_body,
            )
        if resp.status_code >= 400:
            detail = resp.text[:400]
            hint = ""
            if resp.status_code == 402:
                hint = "Top up pay-as-you-go balance at https://fablun.com/topup"
            elif resp.status_code == 401:
                hint = "Re-authenticate via `npx fablun login` or update FABLUN_API_KEY."
            raise ProviderError(
                f"Fablun HTTP {resp.status_code} on {path}: {detail}",
                provider="fablun",
                status_code=resp.status_code,
                hint=hint,
            )
        return resp.json()

    async def get_balance(self) -> dict[str, Any]:
        return await self._request("GET", "/api/v3/balance")

    async def quote(
        self,
        *,
        model: str,
        mode: str = "image-to-video",
        resolution: str = "720p",
        duration: int = 5,
        aspect_ratio: str = "9:16",
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/v3/generations/quote",
            json_body={
                "model": model,
                "mode": mode,
                "resolution": resolution,
                "duration": duration,
                "aspect_ratio": aspect_ratio,
            },
        )

    async def upload_file(self, path: Path) -> str:
        """Upload local media via POST /api/v3/uploads with SHA256 session deduplication."""
        self._require_key()
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest in self._upload_cache:
            return self._upload_cache[digest]

        mime, _ = mimetypes.guess_type(str(path))
        mime = mime or "application/octet-stream"
        url = f"{self.base_url}/api/v3/uploads"
        async with self._client(timeout=90.0) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {self.api_key}", "User-Agent": "anchorlive/1.0.0"},
                files={"file": (path.name, data, mime)},
            )
        if resp.status_code >= 400:
            raise ProviderError(
                f"Fablun upload failed ({resp.status_code}): {resp.text[:300]}",
                provider="fablun",
                status_code=resp.status_code,
            )
        payload = resp.json()
        file_url = str(payload.get("url") or payload.get("file_url") or "").strip()
        if not file_url:
            raise ProviderError(f"Fablun upload response missing `url`: {payload}", provider="fablun")
        self._upload_cache[digest] = file_url
        return file_url

    async def resolve_media_ref(self, ref: Path | str, *, prefer_upload: bool = False) -> str:
        if isinstance(ref, str) and ref.startswith(("http://", "https://", "data:")):
            return ref
        p = Path(ref)
        if not p.is_file():
            raise ProviderError(f"Local media file not found: {p}", provider="fablun")
        if prefer_upload or p.suffix.lower() in {".mp4", ".mov", ".webm"}:
            return await self.upload_file(p)
        return _encode_data_uri(p)

    async def create_image_task(
        self,
        *,
        model: str,
        prompt: str,
        width: int,
        height: int,
        ratio: str = "9:16",
        reference_image: Path | str | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        idem = f"al-{uuid.uuid4()}"
        if model in NATIVE_IMAGE_MODELS:
            body: dict[str, Any] = {
                "model": "h3-image",
                "prompt": prompt,
                "size": _h3_image_size(width, height),
                "output_format": "png",
            }
            if seed is not None and seed >= 0:
                body["seed"] = int(seed)
            if reference_image is not None:
                body["reference_image"] = await self.resolve_media_ref(reference_image)
            return await self._request("POST", "/api/v3/images/generations", json_body=body, idempotency_key=idem)

        body = {
            "model": model,
            "prompt": prompt,
            "mode": "image-edit" if reference_image else "text-to-image",
            "aspect_ratio": ratio,
            "resolution": "2k" if max(width, height) >= 1200 else "1k",
        }
        if reference_image is not None:
            resolved = await self.resolve_media_ref(reference_image)
            if resolved.startswith("http"):
                body["image_url"] = resolved
            else:
                body["image_base64"] = resolved
        return await self._request("POST", "/api/v3/generations", json_body=body, idempotency_key=idem)

    async def create_video_task(
        self,
        *,
        model: str,
        prompt: str,
        first_frame: Path | str,
        last_frame: Path | str | None = None,
        resolution: str = "720p",
        duration_sec: float = 5.0,
        ratio: str = "9:16",
        generate_audio: bool = False,
        seed: int = -1,
    ) -> dict[str, Any]:
        idem = f"al-{uuid.uuid4()}"
        if model in NATIVE_VIDEO_MODELS:
            content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            first_ref = await self.resolve_media_ref(first_frame)
            content.append({"type": "image_url", "image_url": {"url": first_ref}, "role": "first_frame"})
            if last_frame is not None:
                last_ref = await self.resolve_media_ref(last_frame)
                content.append({"type": "image_url", "image_url": {"url": last_ref}, "role": "last_frame"})
            body = {
                "model": model,
                "content": content,
                "resolution": resolution.lower(),
                "duration": int(round(duration_sec)),
                "ratio": ratio,
                "generate_audio": bool(generate_audio),
                "seed": int(seed),
            }
            return await self._request("POST", "/api/v3/contents/generations/tasks", json_body=body, idempotency_key=idem)

        # Unified router video model (magi-2, seedance-2.5, kling-4.0, veo-3.1, etc.)
        body = {
            "model": model,
            "prompt": prompt,
            "mode": "image-to-video",
            "resolution": resolution.upper() if resolution.lower() in {"480p", "720p", "1080p"} else resolution,
            "duration": int(round(duration_sec)),
            "aspect_ratio": ratio,
        }
        first_ref = await self.resolve_media_ref(first_frame)
        if first_ref.startswith("http"):
            body["image_url"] = first_ref
        else:
            body["image_base64"] = first_ref
        if last_frame is not None:
            last_ref = await self.resolve_media_ref(last_frame)
            if last_ref.startswith("http"):
                body["last_image_url"] = last_ref
            else:
                body["last_image_base64"] = last_ref
        return await self._request("POST", "/api/v3/generations", json_body=body, idempotency_key=idem)

    async def create_swap_task(
        self,
        *,
        source_video: Path | str,
        reference_image: Path | str,
        mode: Literal["character_swap", "preserve_scene"] = "character_swap",
        target: str = "",
        prompt: str = "",
        resolution: str = "720p",
        duration_sec: float = 5.0,
        ratio: str = "9:16",
        generate_audio: bool = False,
        seed: int = -1,
    ) -> dict[str, Any]:
        idem = f"al-swap-{uuid.uuid4()}"
        video_url = await self.resolve_media_ref(source_video, prefer_upload=True)
        img_url = await self.resolve_media_ref(reference_image, prefer_upload=True)
        content: list[dict[str, Any]] = []
        if prompt.strip():
            content.append({"type": "text", "text": prompt.strip()})
        content.append({"type": "video_url", "video_url": {"url": video_url}, "role": "reference_video"})
        content.append({"type": "image_url", "image_url": {"url": img_url}, "role": "reference_image"})

        body: dict[str, Any] = {
            "model": "h3-pro",
            "reference_mode": mode,
            "content": content,
            "resolution": resolution.lower(),
            "duration": int(round(duration_sec)),
            "ratio": ratio,
            "generate_audio": bool(generate_audio),
            "seed": int(seed),
        }
        if mode != "character_swap" and target.strip():
            body["reference_target"] = target.strip()[:200]
        return await self._request("POST", "/api/v3/contents/generations/tasks", json_body=body, idempotency_key=idem)

    async def get_task(self, task_id: str) -> dict[str, Any]:
        kind = detect_task_kind(task_id)
        if kind == "ark":
            return await self._request("GET", f"/api/v3/contents/generations/tasks/{task_id}")
        if kind == "router":
            return await self._request("GET", f"/api/v3/generations/{task_id}")
        return await self._request("GET", f"/api/v3/images/tasks/{task_id}")

    async def wait_for_task(
        self,
        task_id: str,
        *,
        poll_interval_sec: float = 2.0,
        timeout_sec: float = 600.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_sec
        while True:
            task = await self.get_task(task_id)
            status = str(task.get("status") or "").lower()
            if status in TERMINAL_STATUSES:
                if status != "succeeded":
                    err_msg = task.get("error") or task.get("message") or status
                    raise ProviderError(
                        f"Fablun task {task_id} ended with status `{status}`: {err_msg}",
                        provider="fablun",
                    )
                return task
            if time.monotonic() >= deadline:
                raise ProviderError(f"Fablun task {task_id} timed out after {timeout_sec}s.", provider="fablun")
            wait_s = float(task.get("poll_after_seconds") or poll_interval_sec)
            await asyncio.sleep(max(0.05, wait_s))

    def resolve_download_url(self, task_id: str, task: dict[str, Any]) -> str:
        kind = detect_task_kind(task_id)
        if kind == "router":
            return f"{self.base_url}/api/v3/generations/{task_id}/media"
        if kind == "ark":
            content = task.get("content") or {}
            return str(content.get("video_url") or task.get("video_url") or "")
        return str(task.get("image_url") or (task.get("output") or {}).get("url") or "")

    async def download_task_media(self, task_id: str, task: dict[str, Any], output_path: Path) -> str:
        url = self.resolve_download_url(task_id, task)
        if not url:
            raise ProviderError(f"No media URL found for Fablun task {task_id}.", provider="fablun")
        headers: dict[str, str] = {}
        if url.startswith(self.base_url):
            headers["Authorization"] = f"Bearer {self.api_key}"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        async with self._client(timeout=120.0) as client:
            resp = await client.get(url, headers=headers, follow_redirects=True)
        if resp.status_code >= 400:
            raise ProviderError(
                f"Failed to download Fablun media ({resp.status_code}) from {url}",
                provider="fablun",
                status_code=resp.status_code,
            )
        output_path.write_bytes(resp.content)
        return url


class FablunImageProvider(ImageProvider):
    name = "fablun"

    def __init__(self, client: FablunClient, model: str = "flux-3") -> None:
        self.client = client
        self.model = model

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
        t0 = time.perf_counter()
        created = await self.client.create_image_task(
            model=self.model,
            prompt=prompt,
            width=width,
            height=height,
            ratio=ratio,
            reference_image=reference_image,
            seed=seed,
        )
        task_id = str(created.get("id") or created.get("task_id") or "")
        if not task_id:
            raise ProviderError(f"Fablun image response missing task id: {created}", provider="fablun")
        task = await self.client.wait_for_task(task_id)
        remote_url = await self.client.download_task_media(task_id, task, output_path)
        return MediaResult(
            path=output_path,
            remote_url=remote_url,
            provider="fablun",
            model=self.model,
            task_id=task_id,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )


class FablunVideoProvider(VideoProvider):
    name = "fablun"
    supports_swap = True

    def __init__(self, client: FablunClient, model: str = "h3-pro") -> None:
        self.client = client
        self.model = model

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
        t0 = time.perf_counter()
        created = await self.client.create_video_task(
            model=self.model,
            prompt=prompt,
            first_frame=first_frame,
            last_frame=last_frame,
            resolution=resolution,
            duration_sec=duration_sec,
            ratio=ratio,
            generate_audio=generate_audio,
            seed=seed,
        )
        task_id = str(created.get("id") or created.get("task_id") or "")
        if not task_id:
            raise ProviderError(f"Fablun video response missing task id: {created}", provider="fablun")
        task = await self.client.wait_for_task(task_id)
        remote_url = await self.client.download_task_media(task_id, task, output_path)
        return MediaResult(
            path=output_path,
            remote_url=remote_url,
            provider="fablun",
            model=self.model,
            task_id=task_id,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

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
        t0 = time.perf_counter()
        created = await self.client.create_swap_task(
            source_video=source_video,
            reference_image=reference_image,
            mode=mode,
            target=target,
            prompt=prompt,
            resolution=resolution,
            duration_sec=duration_sec,
            ratio=ratio,
            generate_audio=generate_audio,
        )
        task_id = str(created.get("id") or created.get("task_id") or "")
        if not task_id:
            raise ProviderError(f"Fablun swap response missing task id: {created}", provider="fablun")
        task = await self.client.wait_for_task(task_id)
        remote_url = await self.client.download_task_media(task_id, task, output_path)
        return MediaResult(
            path=output_path,
            remote_url=remote_url,
            provider="fablun",
            model="h3-pro",
            task_id=task_id,
            elapsed_sec=round(time.perf_counter() - t0, 3),
            metadata={"reference_mode": mode},
        )
