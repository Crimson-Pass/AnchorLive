"""BYO OpenAI-compatible LLM (OpenAI / DeepSeek / Ollama / vLLM) and OpenAI Image providers."""
from __future__ import annotations

import base64
import time
from pathlib import Path

import httpx

from .base import ImageProvider, LLMProvider, MediaResult, ProviderError


class OpenAICompatLLMProvider(LLMProvider):
    name = "openai_compat"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        timeout_sec: float = 7.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self.model = model or "gpt-4o-mini"
        self.timeout_sec = float(timeout_sec or 7.0)
        self._transport = transport

    async def generate_reply(
        self,
        *,
        system_prompt: str,
        user_message: str,
        history: list[dict[str, str]] | None = None,
        max_tokens: int = 120,
        temperature: float = 0.7,
    ) -> str:
        # Allow local Ollama / vLLM endpoints without API keys
        is_local = any(h in self.base_url for h in ("127.0.0.1", "localhost", "0.0.0.0"))
        if not self.api_key and not is_local:
            raise ProviderError("LLM API key is not configured.", provider="openai_compat")

        messages = [{"role": "system", "content": system_prompt}]
        if history:
            messages.extend(history[-6:])
        messages.append({"role": "user", "content": user_message})

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        async with httpx.AsyncClient(timeout=self.timeout_sec, transport=self._transport) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json={
                    "model": self.model,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
            )
        if resp.status_code >= 400:
            raise ProviderError(
                f"LLM HTTP {resp.status_code}: {resp.text[:300]}",
                provider="openai_compat",
                status_code=resp.status_code,
            )
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError("LLM response contained no choices.", provider="openai_compat")
        return str((choices[0].get("message") or {}).get("content") or "").strip()


class OpenAIImageProvider(ImageProvider):
    name = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gpt-image-1",
        base_url: str = "https://api.openai.com/v1",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.model = model or "gpt-image-1"
        self.base_url = base_url.rstrip("/")
        self._transport = transport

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
        if not self.api_key:
            raise ProviderError("OPENAI_API_KEY is not configured.", provider="openai")
        t0 = time.perf_counter()
        size = "1024x1024"
        if height > width:
            size = "1024x1536"
        elif width > height:
            size = "1536x1024"

        async with httpx.AsyncClient(timeout=120.0, transport=self._transport) as client:
            if reference_image is not None and Path(reference_image).is_file():
                ref_path = Path(reference_image)
                resp = await client.post(
                    f"{self.base_url}/images/edits",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    data={"model": self.model, "prompt": prompt, "size": size},
                    files={"image": (ref_path.name, ref_path.read_bytes(), "image/png")},
                )
            else:
                resp = await client.post(
                    f"{self.base_url}/images/generations",
                    headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                    json={"model": self.model, "prompt": prompt, "size": size},
                )
            if resp.status_code >= 400:
                raise ProviderError(f"OpenAI image error {resp.status_code}: {resp.text[:300]}", provider="openai")
            data = resp.json()
            item = (data.get("data") or [{}])[0]
            output_path.parent.mkdir(parents=True, exist_ok=True)
            if item.get("b64_json"):
                output_path.write_bytes(base64.b64decode(item["b64_json"]))
                remote_url = ""
            elif item.get("url"):
                remote_url = str(item["url"])
                dl = await client.get(remote_url, follow_redirects=True)
                dl.raise_for_status()
                output_path.write_bytes(dl.content)
            else:
                raise ProviderError(f"OpenAI image response missing data: {data}", provider="openai")
        return MediaResult(
            path=output_path,
            remote_url=remote_url,
            provider="openai",
            model=self.model,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )
