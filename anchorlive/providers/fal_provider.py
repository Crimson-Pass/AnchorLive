"""BYO fal.ai image and first/last-frame video providers."""
from __future__ import annotations

import mimetypes
import time
from pathlib import Path

import httpx

from .base import ImageProvider, MediaResult, ProviderError, VideoProvider


class FalClientMixin:
    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self._transport = transport
        self._cdn_cache: dict[str, str] = {}

    def _require_key(self) -> None:
        if not self.api_key:
            raise ProviderError("FAL_KEY is not configured.", provider="fal")

    async def upload_media(self, ref: Path | str) -> str:
        if isinstance(ref, str) and ref.startswith(("http://", "https://")):
            return ref
        p = Path(ref)
        key = str(p.resolve())
        if key in self._cdn_cache:
            return self._cdn_cache[key]
        self._require_key()
        mime, _ = mimetypes.guess_type(str(p))
        mime = mime or "application/octet-stream"
        async with httpx.AsyncClient(timeout=60.0, transport=self._transport) as client:
            init = await client.post(
                "https://rest.alpha.fal.ai/storage/upload/initiate?storage_type=fal-cdn-v3",
                headers={"Authorization": f"Key {self.api_key}", "Content-Type": "application/json"},
                json={"file_name": p.name, "content_type": mime},
            )
            if init.status_code >= 400:
                raise ProviderError(f"fal CDN initiate error {init.status_code}: {init.text[:300]}", provider="fal")
            info = init.json()
            put_resp = await client.put(
                info["upload_url"],
                headers={"Content-Type": mime},
                content=p.read_bytes(),
            )
            if put_resp.status_code >= 400:
                raise ProviderError(f"fal CDN put error {put_resp.status_code}", provider="fal")
            file_url = str(info["file_url"])
            self._cdn_cache[key] = file_url
            return file_url


class FalImageProvider(FalClientMixin, ImageProvider):
    name = "fal"

    def __init__(self, *, api_key: str, model: str = "fal-ai/flux-pro/v1.1", transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(api_key, transport=transport)
        self.model = model or "fal-ai/flux-pro/v1.1"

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
        self._require_key()
        t0 = time.perf_counter()
        payload: dict = {
            "prompt": prompt,
            "image_size": {"width": width, "height": height},
        }
        if seed is not None and seed >= 0:
            payload["seed"] = seed
        endpoint = self.model
        if reference_image is not None:
            payload["image_url"] = await self.upload_media(reference_image)
            if "kontext" not in endpoint and "edit" not in endpoint:
                endpoint = "fal-ai/flux-pro/kontext"

        async with httpx.AsyncClient(timeout=120.0, transport=self._transport) as client:
            resp = await client.post(
                f"https://fal.run/{endpoint}",
                headers={"Authorization": f"Key {self.api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            if resp.status_code >= 400:
                raise ProviderError(f"fal image error {resp.status_code}: {resp.text[:300]}", provider="fal")
            data = resp.json()
            img_url = str(((data.get("images") or [{}])[0]).get("url") or (data.get("image") or {}).get("url") or "")
            if not img_url:
                raise ProviderError(f"fal image response missing URL: {data}", provider="fal")
            dl = await client.get(img_url, follow_redirects=True)
            dl.raise_for_status()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(dl.content)
        return MediaResult(
            path=output_path,
            remote_url=img_url,
            provider="fal",
            model=endpoint,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )


class FalVideoProvider(FalClientMixin, VideoProvider):
    name = "fal"

    def __init__(self, *, api_key: str, model: str = "minimax/h3-max-turbo/image-to-video", transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(api_key, transport=transport)
        self.model = model or "minimax/h3-max-turbo/image-to-video"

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
        self._require_key()
        t0 = time.perf_counter()
        first_url = await self.upload_media(first_frame)
        payload: dict = {
            "prompt": prompt,
            "image_url": first_url,
            "duration": float(duration_sec),
            "resolution": "768P" if resolution.lower() in {"720p", "768p"} else resolution.upper(),
            "prompt_expansion_mode": "disabled",
        }
        if last_frame is not None:
            payload["end_image_url"] = await self.upload_media(last_frame)

        async with httpx.AsyncClient(timeout=180.0, transport=self._transport) as client:
            resp = await client.post(
                f"https://fal.run/{self.model}",
                headers={"Authorization": f"Key {self.api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            if resp.status_code >= 400:
                raise ProviderError(f"fal video error {resp.status_code}: {resp.text[:300]}", provider="fal")
            data = resp.json()
            vid_url = str((data.get("video") or {}).get("url") or "")
            if not vid_url:
                raise ProviderError(f"fal video response missing video.url: {data}", provider="fal")
            dl = await client.get(vid_url, follow_redirects=True)
            dl.raise_for_status()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(dl.content)
        return MediaResult(
            path=output_path,
            remote_url=vid_url,
            provider="fal",
            model=self.model,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )
