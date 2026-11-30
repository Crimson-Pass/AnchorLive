"""Local ComfyUI Image & Video providers ($0/clip local GPU execution)."""
from __future__ import annotations

import asyncio
import copy
import json
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from anchorlive.config import get_repo_root
from .base import ImageProvider, MediaResult, ProviderError, VideoProvider


class ComfyUIBase:
    def __init__(self, base_url: str = "http://127.0.0.1:8188", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = (base_url or "http://127.0.0.1:8188").rstrip("/")
        self._transport = transport

    async def _upload_image(self, client: httpx.AsyncClient, path: Path) -> str:
        resp = await client.post(
            f"{self.base_url}/upload/image",
            files={"image": (path.name, path.read_bytes(), "image/png")},
            data={"overwrite": "true"},
        )
        if resp.status_code >= 400:
            raise ProviderError(f"ComfyUI upload failed ({resp.status_code})", provider="comfyui")
        return str(resp.json().get("name") or path.name)

    async def _queue_and_fetch(self, client: httpx.AsyncClient, workflow: dict[str, Any], out_path: Path) -> str:
        client_id = str(uuid.uuid4())
        resp = await client.post(
            f"{self.base_url}/prompt",
            json={"prompt": workflow, "client_id": client_id},
        )
        if resp.status_code >= 400:
            raise ProviderError(f"ComfyUI prompt failed ({resp.status_code}): {resp.text[:250]}", provider="comfyui")
        prompt_id = str(resp.json().get("prompt_id") or "")
        if not prompt_id:
            raise ProviderError("ComfyUI returned empty prompt_id", provider="comfyui")

        while True:
            await asyncio.sleep(1.5)
            hist = await client.get(f"{self.base_url}/history/{prompt_id}")
            hist.raise_for_status()
            data = hist.json()
            entry = data.get(prompt_id)
            if not entry:
                continue
            outputs = entry.get("outputs") or {}
            for node_out in outputs.values():
                for key in ("gifs", "videos", "images"):
                    items = node_out.get(key) or []
                    if items:
                        item = items[0]
                        filename = item["filename"]
                        subfolder = item.get("subfolder", "")
                        ftype = item.get("type", "output")
                        dl = await client.get(
                            f"{self.base_url}/view",
                            params={"filename": filename, "subfolder": subfolder, "type": ftype},
                        )
                        dl.raise_for_status()
                        out_path.parent.mkdir(parents=True, exist_ok=True)
                        out_path.write_bytes(dl.content)
                        return prompt_id


class ComfyUIImageProvider(ComfyUIBase, ImageProvider):
    name = "comfyui"

    def __init__(self, *, base_url: str = "http://127.0.0.1:8188", workflow_path: str = "", transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(base_url, transport=transport)
        default_wf = get_repo_root() / "templates" / "comfyui" / "flux_anchor.json"
        self.workflow_path = Path(workflow_path) if workflow_path else default_wf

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
        wf = copy.deepcopy(json.loads(self.workflow_path.read_text(encoding="utf-8")))
        for node in wf.values():
            ctype = node.get("class_type")
            inputs = node.get("inputs") or {}
            if ctype == "CLIPTextEncode" and inputs.get("text") == "{{POSITIVE_PROMPT}}":
                inputs["text"] = prompt
            elif ctype == "CLIPTextEncode" and inputs.get("text") == "{{NEGATIVE_PROMPT}}":
                inputs["text"] = negative_prompt
            elif ctype == "EmptyLatentImage":
                inputs["width"] = width
                inputs["height"] = height
            elif ctype == "KSampler" and seed is not None and seed >= 0:
                inputs["seed"] = seed

        async with httpx.AsyncClient(timeout=300.0, transport=self._transport) as client:
            pid = await self._queue_and_fetch(client, wf, output_path)
        return MediaResult(
            path=output_path,
            provider="comfyui",
            model="local-flux",
            task_id=pid,
            cost_usd=0.0,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )


class ComfyUIVideoProvider(ComfyUIBase, VideoProvider):
    name = "comfyui"

    def __init__(self, *, base_url: str = "http://127.0.0.1:8188", workflow_path: str = "", transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(base_url, transport=transport)
        default_wf = get_repo_root() / "templates" / "comfyui" / "wan22_flf2v.json"
        self.workflow_path = Path(workflow_path) if workflow_path else default_wf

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
        wf = copy.deepcopy(json.loads(self.workflow_path.read_text(encoding="utf-8")))
        async with httpx.AsyncClient(timeout=600.0, transport=self._transport) as client:
            first_name = await self._upload_image(client, Path(first_frame))
            last_name = await self._upload_image(client, Path(last_frame)) if last_frame else first_name
            for node in wf.values():
                ctype = node.get("class_type")
                inputs = node.get("inputs") or {}
                if ctype == "LoadImage" and inputs.get("image") == "{{FIRST_FRAME}}":
                    inputs["image"] = first_name
                elif ctype == "LoadImage" and inputs.get("image") == "{{LAST_FRAME}}":
                    inputs["image"] = last_name
                elif ctype == "CLIPTextEncode" and inputs.get("text") == "{{POSITIVE_PROMPT}}":
                    inputs["text"] = prompt
                elif ctype == "WanFirstLastFrameToVideo":
                    inputs["length"] = max(25, int(round(duration_sec * 16)) + 1)
            pid = await self._queue_and_fetch(client, wf, output_path)
        return MediaResult(
            path=output_path,
            provider="comfyui",
            model="local-wan2.2-flf2v",
            task_id=pid,
            cost_usd=0.0,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )
