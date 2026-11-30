"""Unit tests with mocked httpx transports for Fablun /api/v3/* and BYO providers."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
from PIL import Image

from anchorlive.config import discover_fablun_cli_key
from anchorlive.providers import (
    ComfyUIImageProvider,
    FablunClient,
    FablunImageProvider,
    FablunVideoProvider,
    FalVideoProvider,
    GeminiLLMProvider,
    GeminiVideoProvider,
    OpenAICompatLLMProvider,
)


def _dummy_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), (120, 140, 180)).save(path)
    return path


def test_fablun_h3_video_and_swap_and_router_flows(tmp_path: Path):
    seen_requests: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = None
        if request.content and "application/json" in (request.headers.get("content-type") or ""):
            body = json.loads(request.content.decode("utf-8"))
        seen_requests.append((request.method, path, body))

        assert request.headers.get("authorization") == "Bearer sk-fablun-test-key"

        if path == "/api/v3/uploads":
            return httpx.Response(200, json={"url": "https://cdn.fablun.test/u/media_1.bin"})
        if path == "/api/v3/images/generations":
            return httpx.Response(200, json={"id": "img_001"})
        if path == "/api/v3/images/tasks/img_001":
            return httpx.Response(200, json={"id": "img_001", "status": "succeeded", "image_url": "https://cdn.fablun.test/out.png"})
        if path == "/api/v3/contents/generations/tasks" and request.method == "POST":
            return httpx.Response(200, json={"id": "cgt-ark-001"})
        if path == "/api/v3/contents/generations/tasks/cgt-ark-001":
            return httpx.Response(
                200,
                json={"id": "cgt-ark-001", "status": "succeeded", "content": {"video_url": "https://cdn.fablun.test/out_h3.mp4"}},
            )
        if path == "/api/v3/generations" and request.method == "POST":
            return httpx.Response(200, json={"id": "gen_router_001"})
        if path == "/api/v3/generations/gen_router_001":
            return httpx.Response(200, json={"id": "gen_router_001", "status": "succeeded"})
        if path == "/api/v3/generations/gen_router_001/media":
            return httpx.Response(200, content=b"FAKE_ROUTER_MP4_BYTES")
        if path.startswith("/out"):
            return httpx.Response(200, content=b"FAKE_CDN_BYTES")
        return httpx.Response(404, json={"error": f"Unhandled {path}"})

    # Also test CDN domain downloads
    def full_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "cdn.fablun.test":
            return httpx.Response(200, content=b"FAKE_CDN_BYTES")
        return handler(request)

    transport = httpx.MockTransport(full_handler)
    client = FablunClient(api_key="sk-fablun-test-key", base_url="https://fablun.com", transport=transport)

    f0 = _dummy_png(tmp_path / "f0.png")
    f1 = _dummy_png(tmp_path / "f1.png")
    src_vid = tmp_path / "src.mp4"
    src_vid.write_bytes(b"FAKE_MP4")

    async def _run():
        # 1. H3 Image
        img_p = FablunImageProvider(client, model="h3-image")
        res_img = await img_p.generate_image(prompt="cozy anchor", output_path=tmp_path / "anc.png", width=768, height=1344, ratio="9:16")
        assert res_img.task_id == "img_001"
        assert (tmp_path / "anc.png").read_bytes() == b"FAKE_CDN_BYTES"

        # 2. H3 Pro first+last frame video
        vid_h3 = FablunVideoProvider(client, model="h3-pro")
        res_h3 = await vid_h3.generate_video(
            prompt="hair tuck",
            first_frame=f0,
            last_frame=f1,
            output_path=tmp_path / "h3.mp4",
            duration_sec=5.0,
            resolution="720p",
            ratio="9:16",
        )
        assert res_h3.task_id == "cgt-ark-001"
        assert (tmp_path / "h3.mp4").read_bytes() == b"FAKE_CDN_BYTES"

        # 3. H3 Pro Character Swap
        res_swap = await vid_h3.swap_video(
            source_video=src_vid,
            reference_image=f0,
            output_path=tmp_path / "swap.mp4",
            mode="character_swap",
        )
        assert res_swap.task_id == "cgt-ark-001"

        # 4. Router video model (magi-2 -> /api/v3/generations + /media download)
        vid_magi = FablunVideoProvider(client, model="magi-2")
        res_magi = await vid_magi.generate_video(
            prompt="talk warmly",
            first_frame=f0,
            last_frame=f1,
            output_path=tmp_path / "magi.mp4",
            duration_sec=5.0,
            resolution="720p",
            ratio="9:16",
        )
        assert res_magi.task_id == "gen_router_001"
        assert (tmp_path / "magi.mp4").read_bytes() == b"FAKE_ROUTER_MP4_BYTES"

    asyncio.run(_run())

    # Assert H3 swap body carried reference_mode & reference_video/image roles
    swap_posts = [b for m, p, b in seen_requests if m == "POST" and p == "/api/v3/contents/generations/tasks" and b and "reference_mode" in b]
    assert len(swap_posts) == 1
    assert swap_posts[0]["reference_mode"] == "character_swap"
    roles = [c.get("role") for c in swap_posts[0]["content"]]
    assert roles == ["reference_video", "reference_image"]


def test_discover_fablun_cli_key_reads_home_json(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg_dir = tmp_path / ".config" / "fablun"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "config.json").write_text(json.dumps({"apiKey": "sk-fablun-cli-999"}), encoding="utf-8")
    assert discover_fablun_cli_key() == "sk-fablun-cli-999"


def test_byo_providers_fal_openai_gemini_comfyui(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path
        if host == "rest.alpha.fal.ai":
            return httpx.Response(200, json={"upload_url": "https://cdn.fal.test/put", "file_url": "https://cdn.fal.test/img.png"})
        if host == "cdn.fal.test":
            return httpx.Response(200, content=b"FAL_BYTES")
        if host == "fal.run":
            return httpx.Response(200, json={"video": {"url": "https://cdn.fal.test/vid.mp4"}})
        if host == "api.deepseek.com":
            return httpx.Response(200, json={"choices": [{"message": {"content": "辛苦啦宝子，快歇会儿呀～"}}]})
        if host == "generativelanguage.googleapis.com":
            if path == "/v1beta/interactions":
                return httpx.Response(200, json={"id": "int_001", "status": "completed", "output_video": {"uri": "https://cdn.fal.test/omni.mp4"}})
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Hey welcome in!"}]}}]})
        if host == "127.0.0.1" and path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "comfy_001"})
        if host == "127.0.0.1" and path == "/history/comfy_001":
            return httpx.Response(200, json={"comfy_001": {"outputs": {"9": {"images": [{"filename": "anc.png", "subfolder": "", "type": "output"}]}}}})
        if host == "127.0.0.1" and path == "/view":
            return httpx.Response(200, content=b"COMFY_PNG")
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    f0 = _dummy_png(tmp_path / "f0.png")

    async def _run():
        fal_v = FalVideoProvider(api_key="fal_test", transport=transport)
        r_fal = await fal_v.generate_video(prompt="smile", first_frame=f0, last_frame=f0, output_path=tmp_path / "fal.mp4")
        assert r_fal.path.read_bytes() == b"FAL_BYTES"

        llm = OpenAICompatLLMProvider(api_key="sk-ds", base_url="https://api.deepseek.com/v1", model="deepseek-chat", transport=transport)
        assert "辛苦啦" in await llm.generate_reply(system_prompt="sys", user_message="hi")

        gem = GeminiLLMProvider(api_key="gem-key", transport=transport)
        assert await gem.generate_reply(system_prompt="sys", user_message="hi") == "Hey welcome in!"

        gem_v = GeminiVideoProvider(api_key="gem-key", model="gemini-omni-1.2-flash", transport=transport)
        r_gem_v = await gem_v.generate_video(
            prompt="blink softly",
            first_frame=f0,
            last_frame=f0,
            output_path=tmp_path / "omni.mp4",
            duration_sec=4.0,
            resolution="720p",
            ratio="9:16",
        )
        assert r_gem_v.path.read_bytes() == b"FAL_BYTES"

        comfy = ComfyUIImageProvider(base_url="http://127.0.0.1:8188", transport=transport)
        r_comfy = await comfy.generate_image(prompt="cat", output_path=tmp_path / "comfy.png", width=768, height=1344)
        assert r_comfy.path.read_bytes() == b"COMFY_PNG"

    asyncio.run(_run())
