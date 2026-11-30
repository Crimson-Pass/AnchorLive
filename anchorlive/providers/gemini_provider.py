"""BYO Google Gemini LLM, Image, Video, and TTS adapters via Gemini REST API."""
from __future__ import annotations

import asyncio
import base64
import subprocess
import time
import wave
from pathlib import Path

import httpx

from .base import ImageProvider, LLMProvider, MediaResult, ProviderError, TTSProvider, VideoProvider


class GeminiBase:
    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (api_key or "").strip()
        self._transport = transport
        self.base_url = "https://generativelanguage.googleapis.com/v1beta"

    def _require_key(self) -> None:
        if not self.api_key:
            raise ProviderError("GEMINI_API_KEY is not configured.", provider="gemini")

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        json_body: dict,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = await client.post(url, params={"key": self.api_key}, json=json_body)
                if resp.status_code >= 500 and attempt < 2:
                    await asyncio.sleep(3.0 * (attempt + 1))
                    continue
                return resp
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                if attempt < 2:
                    await asyncio.sleep(3.0 * (attempt + 1))
                    continue
                raise
        assert last_exc is not None
        raise last_exc


class GeminiLLMProvider(GeminiBase, LLMProvider):
    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash",
        timeout_sec: float = 7.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(api_key, transport=transport)
        self.model = model or "gemini-2.5-flash"
        self.timeout_sec = float(timeout_sec or 7.0)

    async def generate_reply(
        self,
        *,
        system_prompt: str,
        user_message: str,
        history: list[dict[str, str]] | None = None,
        max_tokens: int = 120,
        temperature: float = 0.7,
    ) -> str:
        self._require_key()
        contents = []
        if history:
            for item in history[-6:]:
                role = "model" if item.get("role") == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": item.get("content", "")}]})
        contents.append({"role": "user", "parts": [{"text": user_message}]})

        async with httpx.AsyncClient(timeout=self.timeout_sec, transport=self._transport) as client:
            resp = await client.post(
                f"{self.base_url}/models/{self.model}:generateContent",
                params={"key": self.api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": contents,
                    "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
                },
            )
        if resp.status_code >= 400:
            raise ProviderError(f"Gemini LLM error {resp.status_code}: {resp.text[:300]}", provider="gemini")
        data = resp.json()
        parts = (((data.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
        return "".join(str(p.get("text") or "") for p in parts).strip()


class GeminiImageProvider(GeminiBase, ImageProvider):
    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash-image",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(api_key, transport=transport)
        self.model = model or "gemini-2.5-flash-image"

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
        parts: list[dict] = [{"text": prompt}]
        if reference_image is not None and Path(reference_image).is_file():
            raw = base64.b64encode(Path(reference_image).read_bytes()).decode("ascii")
            parts.append({"inlineData": {"mimeType": "image/png", "data": raw}})

        async with httpx.AsyncClient(timeout=120.0, transport=self._transport) as client:
            resp = await self._post_with_retry(
                client,
                f"{self.base_url}/models/{self.model}:generateContent",
                json_body={
                    "contents": [{"parts": parts}],
                    "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": ratio}},
                },
            )
        if resp.status_code >= 400:
            raise ProviderError(f"Gemini image error {resp.status_code}: {resp.text[:300]}", provider="gemini")
        data = resp.json()
        cands = (((data.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
        for p in cands:
            inline = p.get("inlineData") or p.get("inline_data")
            if inline and inline.get("data"):
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(base64.b64decode(inline["data"]))
                return MediaResult(
                    path=output_path,
                    provider="gemini",
                    model=self.model,
                    elapsed_sec=round(time.perf_counter() - t0, 3),
                )
        raise ProviderError("Gemini image response contained no image bytes.", provider="gemini")


class GeminiVideoProvider(GeminiBase, VideoProvider):
    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-omni-1.2-flash",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(api_key, transport=transport)
        self.model = model or "gemini-omni-1.2-flash"

    @staticmethod
    def _build_omni_prompt(prompt: str, first_frame: Path | str, last_frame: Path | str | None) -> str:
        clean = (prompt or "").strip()
        lower = clean.lower()
        if "first frame" in lower or "starting frame" in lower:
            return clean
        if last_frame is not None and Path(last_frame).is_file():
            if Path(last_frame).resolve() == Path(first_frame).resolve():
                hint = "Use this image as both the starting frame and the final frame."
            else:
                hint = "Use the first image as the starting frame and the second image as the final frame."
        else:
            hint = "Use this image as the starting frame."
        if not clean:
            return hint
        sep = "" if clean[-1] in ".!?" else "."
        return f"{clean}{sep} {hint}"

    @staticmethod
    def _extract_omni_video_payload(data: dict) -> tuple[bytes | None, str]:
        ov = data.get("output_video")
        if isinstance(ov, dict):
            if ov.get("data"):
                return base64.b64decode(ov["data"]), ""
            if ov.get("uri"):
                return None, str(ov["uri"])
        for out in data.get("outputs") or []:
            if isinstance(out, dict) and out.get("type") == "video":
                if out.get("data"):
                    return base64.b64decode(out["data"]), ""
                if out.get("uri"):
                    return None, str(out["uri"])
        for step in data.get("steps") or []:
            if isinstance(step, dict) and step.get("type") == "model_output":
                for item in step.get("content") or []:
                    if isinstance(item, dict) and item.get("type") == "video":
                        if item.get("data"):
                            return base64.b64decode(item["data"]), ""
                        if item.get("uri"):
                            return None, str(item["uri"])
        return None, ""

    async def _generate_omni_video(
        self,
        *,
        prompt: str,
        first_frame: Path | str,
        last_frame: Path | str | None,
        output_path: Path,
        duration_sec: float,
        resolution: str,
        ratio: str,
    ) -> MediaResult:
        t0 = time.perf_counter()
        first_b64 = base64.b64encode(Path(first_frame).read_bytes()).decode("ascii")
        input_parts: list[dict] = [{"type": "image", "data": first_b64, "mime_type": "image/png"}]
        has_last = last_frame is not None and Path(last_frame).is_file()
        if has_last:
            last_b64 = base64.b64encode(Path(last_frame).read_bytes()).decode("ascii")
            input_parts.append({"type": "image", "data": last_b64, "mime_type": "image/png"})
        input_parts.append({"type": "text", "text": self._build_omni_prompt(prompt, first_frame, last_frame)})

        max_dur = 10 if has_last else 15
        dur_int = max(3, min(max_dur, int(round(duration_sec))))
        res_norm = (resolution or "720p").lower().strip()
        if res_norm not in {"360p", "720p", "1080p", "4k"}:
            res_norm = "720p"

        body = {
            "model": self.model,
            "input": input_parts,
            "response_format": {
                "type": "video",
                "aspect_ratio": ratio if ratio in {"16:9", "9:16"} else "9:16",
                "duration": f"{dur_int}s",
                "resolution": res_norm,
            },
        }

        async with httpx.AsyncClient(timeout=180.0, transport=self._transport) as client:
            resp = await self._post_with_retry(
                client,
                f"{self.base_url}/interactions",
                json_body=body,
            )
            if resp.status_code >= 400:
                raise ProviderError(f"Gemini Omni video error {resp.status_code}: {resp.text[:350]}", provider="gemini")
            data = resp.json()
            iid = str(data.get("id") or "")
            while str(data.get("status") or "").lower() in {"queued", "in_progress"} and iid:
                await asyncio.sleep(3.0)
                poll = await client.get(f"{self.base_url}/interactions/{iid}", params={"key": self.api_key})
                poll.raise_for_status()
                data = poll.json()

            raw_bytes, uri = self._extract_omni_video_payload(data)
            if raw_bytes is None and uri:
                dl_url = uri if uri.startswith("http") else f"{self.base_url}/{uri.lstrip('/')}"
                dl = await client.get(dl_url, params={"key": self.api_key}, follow_redirects=True)
                dl.raise_for_status()
                raw_bytes = dl.content

            if not raw_bytes:
                raise ProviderError(f"Gemini Omni finished without video payload: {str(data)[:300]}", provider="gemini")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(raw_bytes)
            return MediaResult(
                path=output_path,
                remote_url=uri,
                provider="gemini",
                model=self.model,
                task_id=iid,
                elapsed_sec=round(time.perf_counter() - t0, 3),
            )

    async def edit_video_lipsync(
        self,
        *,
        source_video: Path | str,
        prompt: str,
        output_path: Path,
        duration_sec: float,
        resolution: str = "720p",
        ratio: str = "9:16",
        anchor_images: list[Path | str] | None = None,
    ) -> MediaResult:
        """Edit an audio-muxed source video on Vertex AI Gemini Omni to synthesize matching lip-sync."""
        if not self.model.startswith("gemini-omni"):
            raise ProviderError("edit_video_lipsync requires a gemini-omni-* model.", provider="vertex_ai")
        t0 = time.perf_counter()
        vid_b64 = base64.b64encode(Path(source_video).read_bytes()).decode("ascii")
        input_parts: list[dict] = [{"type": "video", "data": vid_b64, "mime_type": "video/mp4"}]
        for img_p in anchor_images or []:
            if Path(img_p).is_file():
                img_b64 = base64.b64encode(Path(img_p).read_bytes()).decode("ascii")
                input_parts.append({"type": "image", "data": img_b64, "mime_type": "image/png"})
        input_parts.append({"type": "text", "text": prompt})

        dur_int = max(3, min(15, int(round(duration_sec))))
        res_norm = (resolution or "720p").lower().strip()
        if res_norm not in {"360p", "720p", "1080p", "4k"}:
            res_norm = "720p"

        body = {
            "model": self.model,
            "input": input_parts,
            "response_format": {
                "type": "video",
                "aspect_ratio": ratio if ratio in {"16:9", "9:16"} else "9:16",
                "duration": f"{dur_int}s",
                "resolution": res_norm,
            },
        }
        bases = [
            f"https://aiplatform.googleapis.com/v1beta1/projects/{self.project_id}/locations/global",
            f"https://{self.location}-aiplatform.googleapis.com/v1beta1/projects/{self.project_id}/locations/{self.location}",
        ]
        async with httpx.AsyncClient(timeout=240.0, transport=self._transport) as client:
            used_base = bases[0]
            resp = await self._post_with_retry(client, f"{used_base}/interactions", json_body=body)
            if resp.status_code == 404:
                used_base = bases[1]
                resp = await self._post_with_retry(client, f"{used_base}/interactions", json_body=body)
            if resp.status_code >= 400:
                raise ProviderError(
                    f"Vertex AI Omni lip-sync error {resp.status_code}: {resp.text[:400]}",
                    provider="vertex_ai",
                )
            data = resp.json()
            iid = str(data.get("id") or "")
            while str(data.get("status") or "").lower() in {"queued", "in_progress"} and iid:
                await asyncio.sleep(3.0)
                poll = await client.get(f"{used_base}/interactions/{iid}", headers=self._headers())
                if poll.status_code >= 400:
                    raise ProviderError(
                        f"Vertex AI Omni poll error {poll.status_code}: {poll.text[:350]}",
                        provider="vertex_ai",
                    )
                data = poll.json()

            raw_bytes, uri = GeminiVideoProvider._extract_omni_video_payload(data)
            if raw_bytes is None and uri:
                dl_url = uri if uri.startswith("http") else f"{used_base}/{uri.lstrip('/')}"
                dl = await client.get(dl_url, headers=self._headers(), follow_redirects=True)
                dl.raise_for_status()
                raw_bytes = dl.content

            if not raw_bytes:
                raise ProviderError(
                    f"Vertex AI Omni lip-sync finished without video payload: {str(data)[:350]}",
                    provider="vertex_ai",
                )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(raw_bytes)
            return MediaResult(
                path=output_path,
                remote_url=uri,
                provider="vertex_ai",
                model=self.model,
                task_id=iid,
                elapsed_sec=round(time.perf_counter() - t0, 3),
            )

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
        if self.model.startswith("gemini-omni"):
            return await self._generate_omni_video(
                prompt=prompt,
                first_frame=first_frame,
                last_frame=last_frame,
                output_path=output_path,
                duration_sec=duration_sec,
                resolution=resolution,
                ratio=ratio,
            )
        t0 = time.perf_counter()
        first_b64 = base64.b64encode(Path(first_frame).read_bytes()).decode("ascii")
        instance: dict = {
            "prompt": prompt,
            "image": {"bytesBase64Encoded": first_b64, "mimeType": "image/png"},
        }
        if last_frame is not None and Path(last_frame).is_file():
            last_b64 = base64.b64encode(Path(last_frame).read_bytes()).decode("ascii")
            instance["lastFrame"] = {"bytesBase64Encoded": last_b64, "mimeType": "image/png"}

        async with httpx.AsyncClient(timeout=180.0, transport=self._transport) as client:
            resp = await client.post(
                f"{self.base_url}/models/{self.model}:predictLongRunning",
                params={"key": self.api_key},
                json={"instances": [instance], "parameters": {"aspectRatio": ratio}},
            )
            if resp.status_code >= 400:
                raise ProviderError(f"Gemini video error {resp.status_code}: {resp.text[:300]}", provider="gemini")
            op_name = resp.json().get("name")
            if not op_name:
                raise ProviderError("Gemini video operation missing name.", provider="gemini")
            while True:
                await asyncio.sleep(2.0)
                poll = await client.get(f"{self.base_url}/{op_name}", params={"key": self.api_key})
                poll.raise_for_status()
                op = poll.json()
                if op.get("done"):
                    videos = ((op.get("response") or {}).get("generateVideoResponse") or {}).get("generatedSamples") or []
                    if not videos:
                        raise ProviderError(f"Gemini video finished without output: {op}", provider="gemini")
                    uri = str((videos[0].get("video") or {}).get("uri") or "")
                    dl = await client.get(uri, params={"key": self.api_key}, follow_redirects=True)
                    dl.raise_for_status()
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(dl.content)
                    return MediaResult(
                        path=output_path,
                        remote_url=uri,
                        provider="gemini",
                        model=self.model,
                        task_id=op_name,
                        elapsed_sec=round(time.perf_counter() - t0, 3),
                    )


class VertexAIVideoProvider(VideoProvider):
    """Vertex AI video generation via gcloud OAuth (Gemini Omni Interactions + Veo 3.1 LRO)."""

    name = "vertex_ai"

    def __init__(
        self,
        *,
        project_id: str,
        location: str = "us-central1",
        model: str = "gemini-omni-1.2-flash",
        access_token: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.project_id = (project_id or "").strip()
        self.location = (location or "us-central1").strip()
        self.model = (model or "gemini-omni-1.2-flash").strip()
        self._explicit_token = (access_token or "").strip()
        self._cached_token = ""
        self._token_fetched_at = 0.0
        self._transport = transport

    def _get_access_token(self) -> str:
        if self._explicit_token:
            return self._explicit_token
        now = time.monotonic()
        if self._cached_token and (now - self._token_fetched_at) < 2700.0:
            return self._cached_token
        try:
            tok = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
        except Exception as exc:
            raise ProviderError(f"Failed to obtain gcloud OAuth access token: {exc}", provider="vertex_ai") from exc
        if not tok:
            raise ProviderError("gcloud auth print-access-token returned empty token.", provider="vertex_ai")
        self._cached_token = tok
        self._token_fetched_at = now
        return tok

    def _headers(self) -> dict[str, str]:
        if not self.project_id:
            raise ProviderError("Vertex AI project_id is not configured.", provider="vertex_ai")
        return {
            "Authorization": f"Bearer {self._get_access_token()}",
            "x-goog-user-project": self.project_id,
            "Content-Type": "application/json",
        }

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        json_body: dict,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = await client.post(url, headers=self._headers(), json=json_body)
                if resp.status_code >= 500 and attempt < 2:
                    await asyncio.sleep(3.0 * (attempt + 1))
                    continue
                return resp
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                if attempt < 2:
                    await asyncio.sleep(3.0 * (attempt + 1))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    async def _generate_omni_video(
        self,
        *,
        prompt: str,
        first_frame: Path | str,
        last_frame: Path | str | None,
        output_path: Path,
        duration_sec: float,
        resolution: str,
        ratio: str,
    ) -> MediaResult:
        t0 = time.perf_counter()
        first_b64 = base64.b64encode(Path(first_frame).read_bytes()).decode("ascii")
        input_parts: list[dict] = [{"type": "image", "data": first_b64, "mime_type": "image/png"}]
        has_last = last_frame is not None and Path(last_frame).is_file()
        if has_last:
            last_b64 = base64.b64encode(Path(last_frame).read_bytes()).decode("ascii")
            input_parts.append({"type": "image", "data": last_b64, "mime_type": "image/png"})
        input_parts.append({"type": "text", "text": GeminiVideoProvider._build_omni_prompt(prompt, first_frame, last_frame)})

        max_dur = 10 if has_last else 15
        dur_int = max(3, min(max_dur, int(round(duration_sec))))
        res_norm = (resolution or "720p").lower().strip()
        if res_norm not in {"360p", "720p", "1080p", "4k"}:
            res_norm = "720p"

        body = {
            "model": self.model,
            "input": input_parts,
            "response_format": {
                "type": "video",
                "aspect_ratio": ratio if ratio in {"16:9", "9:16"} else "9:16",
                "duration": f"{dur_int}s",
                "resolution": res_norm,
            },
        }
        bases = [
            f"https://aiplatform.googleapis.com/v1beta1/projects/{self.project_id}/locations/global",
            f"https://{self.location}-aiplatform.googleapis.com/v1beta1/projects/{self.project_id}/locations/{self.location}",
        ]
        async with httpx.AsyncClient(timeout=180.0, transport=self._transport) as client:
            used_base = bases[0]
            resp = await self._post_with_retry(client, f"{used_base}/interactions", json_body=body)
            if resp.status_code == 404:
                used_base = bases[1]
                resp = await self._post_with_retry(client, f"{used_base}/interactions", json_body=body)
            if resp.status_code >= 400:
                raise ProviderError(
                    f"Vertex AI Omni video error {resp.status_code}: {resp.text[:400]}",
                    provider="vertex_ai",
                )
            data = resp.json()
            iid = str(data.get("id") or "")
            while str(data.get("status") or "").lower() in {"queued", "in_progress"} and iid:
                await asyncio.sleep(3.0)
                poll = await client.get(f"{used_base}/interactions/{iid}", headers=self._headers())
                if poll.status_code >= 400:
                    raise ProviderError(
                        f"Vertex AI Omni poll error {poll.status_code}: {poll.text[:350]}",
                        provider="vertex_ai",
                    )
                data = poll.json()

            raw_bytes, uri = GeminiVideoProvider._extract_omni_video_payload(data)
            if raw_bytes is None and uri:
                dl_url = uri if uri.startswith("http") else f"{used_base}/{uri.lstrip('/')}"
                dl = await client.get(dl_url, headers=self._headers(), follow_redirects=True)
                dl.raise_for_status()
                raw_bytes = dl.content

            if not raw_bytes:
                raise ProviderError(f"Vertex AI Omni finished without video payload: {str(data)[:300]}", provider="vertex_ai")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(raw_bytes)
            return MediaResult(
                path=output_path,
                remote_url=uri,
                provider="vertex_ai",
                model=self.model,
                task_id=iid,
                elapsed_sec=round(time.perf_counter() - t0, 3),
            )

    async def _generate_veo_video(
        self,
        *,
        prompt: str,
        first_frame: Path | str,
        last_frame: Path | str | None,
        output_path: Path,
        duration_sec: float,
        resolution: str,
        ratio: str,
        generate_audio: bool,
    ) -> MediaResult:
        t0 = time.perf_counter()
        first_b64 = base64.b64encode(Path(first_frame).read_bytes()).decode("ascii")
        instance: dict = {
            "prompt": prompt,
            "image": {"bytesBase64Encoded": first_b64, "mimeType": "image/png"},
        }
        if last_frame is not None and Path(last_frame).is_file():
            last_b64 = base64.b64encode(Path(last_frame).read_bytes()).decode("ascii")
            instance["lastFrame"] = {"bytesBase64Encoded": last_b64, "mimeType": "image/png"}

        if duration_sec <= 4.5:
            dur_int = 4
        elif duration_sec <= 6.5:
            dur_int = 6
        else:
            dur_int = 8
        res_norm = (resolution or "720p").lower().strip()
        if res_norm not in {"720p", "1080p", "4k"}:
            res_norm = "720p"

        model_base = (
            f"https://{self.location}-aiplatform.googleapis.com/v1/projects/{self.project_id}"
            f"/locations/{self.location}/publishers/google/models/{self.model}"
        )
        body = {
            "instances": [instance],
            "parameters": {
                "aspectRatio": ratio if ratio in {"16:9", "9:16"} else "9:16",
                "durationSeconds": dur_int,
                "resolution": res_norm,
                "generateAudio": bool(generate_audio),
                "sampleCount": 1,
            },
        }
        async with httpx.AsyncClient(timeout=180.0, transport=self._transport) as client:
            resp = await self._post_with_retry(client, f"{model_base}:predictLongRunning", json_body=body)
            if resp.status_code >= 400:
                raise ProviderError(
                    f"Vertex AI Veo error {resp.status_code}: {resp.text[:400]}",
                    provider="vertex_ai",
                )
            op_name = str(resp.json().get("name") or "")
            if not op_name:
                raise ProviderError("Vertex AI Veo operation missing name.", provider="vertex_ai")

            deadline = time.monotonic() + 300.0
            while True:
                if time.monotonic() > deadline:
                    raise ProviderError(f"Vertex AI Veo timed out waiting for {op_name}", provider="vertex_ai")
                await asyncio.sleep(4.0)
                poll = await self._post_with_retry(
                    client,
                    f"{model_base}:fetchPredictOperation",
                    json_body={"operationName": op_name},
                )
                if poll.status_code >= 400:
                    raise ProviderError(
                        f"Vertex AI Veo poll error {poll.status_code}: {poll.text[:350]}",
                        provider="vertex_ai",
                    )
                op = poll.json()
                if op.get("done"):
                    if op.get("error"):
                        raise ProviderError(f"Vertex AI Veo operation failed: {op['error']}", provider="vertex_ai")
                    r = op.get("response") or {}
                    videos = r.get("videos") or (r.get("generateVideoResponse") or {}).get("generatedSamples") or []
                    if not videos:
                        raise ProviderError(f"Vertex AI Veo finished without videos: {str(op)[:350]}", provider="vertex_ai")
                    v0 = videos[0]
                    raw_bytes: bytes | None = None
                    uri = ""
                    if isinstance(v0, dict):
                        if v0.get("bytesBase64Encoded"):
                            raw_bytes = base64.b64decode(v0["bytesBase64Encoded"])
                        elif isinstance(v0.get("video"), dict) and v0["video"].get("uri"):
                            uri = str(v0["video"]["uri"])
                        elif v0.get("gcsUri"):
                            uri = str(v0["gcsUri"])
                    if raw_bytes is None and uri.startswith("http"):
                        dl = await client.get(uri, headers=self._headers(), follow_redirects=True)
                        dl.raise_for_status()
                        raw_bytes = dl.content
                    if not raw_bytes:
                        raise ProviderError(f"Vertex AI Veo output missing bytes: {str(v0)[:300]}", provider="vertex_ai")
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(raw_bytes)
                    return MediaResult(
                        path=output_path,
                        remote_url=uri,
                        provider="vertex_ai",
                        model=self.model,
                        task_id=op_name,
                        elapsed_sec=round(time.perf_counter() - t0, 3),
                    )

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
        if self.model.startswith("gemini-omni"):
            return await self._generate_omni_video(
                prompt=prompt,
                first_frame=first_frame,
                last_frame=last_frame,
                output_path=output_path,
                duration_sec=duration_sec,
                resolution=resolution,
                ratio=ratio,
            )
        return await self._generate_veo_video(
            prompt=prompt,
            first_frame=first_frame,
            last_frame=last_frame,
            output_path=output_path,
            duration_sec=duration_sec,
            resolution=resolution,
            ratio=ratio,
            generate_audio=generate_audio,
        )


class GeminiTTSProvider(GeminiBase, TTSProvider):
    name = "gemini_tts"

    def __init__(
        self,
        *,
        api_key: str,
        default_voice: str = "Aoede",
        model: str = "gemini-3.8-flash-tts",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(api_key, transport=transport)
        self.default_voice = default_voice or "Aoede"
        self.model = model or "gemini-3.8-flash-tts"

    async def synthesize(
        self,
        *,
        text: str,
        output_path: Path,
        voice: str = "",
        ref_audio_path: Path | None = None,
        emo_audio_path: Path | None = None,
    ) -> MediaResult:
        self._require_key()
        t0 = time.perf_counter()
        use_voice = voice or self.default_voice
        if "3.8" in self.model or "3.1" in self.model:
            tts_body = {
                "model": self.model,
                "input": [
                    {
                        "type": "user_input",
                        "content": [
                            {
                                "type": "text",
                                "text": text,
                                "annotations": [
                                    {
                                        "type": "speech_metadata",
                                        "style": "warm, natural, friendly livestream host speaking clearly",
                                    }
                                ],
                            }
                        ],
                    }
                ],
                "response_format": {"type": "audio"},
                "generation_config": {"speech_config": [{"voice": use_voice}]},
            }
            async with httpx.AsyncClient(timeout=60.0, transport=self._transport) as client:
                resp = await self._post_with_retry(
                    client,
                    f"{self.base_url}/interactions",
                    json_body=tts_body,
                )
            if resp.status_code >= 400:
                raise ProviderError(f"Gemini TTS error {resp.status_code}: {resp.text[:300]}", provider="gemini_tts")
            data = resp.json()
            audio_bytes: bytes | None = None
            for step in data.get("steps") or []:
                if isinstance(step, dict) and step.get("type") == "model_output":
                    for item in step.get("content") or []:
                        if isinstance(item, dict) and item.get("type") == "audio" and item.get("data"):
                            audio_bytes = base64.b64decode(item["data"])
            if audio_bytes:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                if audio_bytes.startswith(b"RIFF"):
                    output_path.write_bytes(audio_bytes)
                else:
                    with wave.open(str(output_path), "wb") as wf:
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(24000)
                        wf.writeframes(audio_bytes)
                return MediaResult(
                    path=output_path,
                    provider="gemini_tts",
                    model=self.model,
                    elapsed_sec=round(time.perf_counter() - t0, 3),
                )
            raise ProviderError("Gemini 3.8 TTS returned no audio payload.", provider="gemini_tts")

        async with httpx.AsyncClient(timeout=60.0, transport=self._transport) as client:
            resp = await client.post(
                f"{self.base_url}/models/{self.model}:generateContent",
                params={"key": self.api_key},
                json={
                    "contents": [{"parts": [{"text": f"Read aloud naturally: {text}"}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": use_voice}}},
                    },
                },
            )
        if resp.status_code >= 400:
            raise ProviderError(f"Gemini TTS error {resp.status_code}: {resp.text[:300]}", provider="gemini_tts")
        data = resp.json()
        parts = (((data.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
        for p in parts:
            inline = p.get("inlineData") or {}
            if inline.get("data"):
                pcm = base64.b64decode(inline["data"])
                output_path.parent.mkdir(parents=True, exist_ok=True)
                with wave.open(str(output_path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(24000)
                    wf.writeframes(pcm)
                return MediaResult(
                    path=output_path,
                    provider="gemini_tts",
                    model=self.model,
                    elapsed_sec=round(time.perf_counter() - t0, 3),
                )
        raise ProviderError("Gemini TTS returned no audio payload.", provider="gemini_tts")
