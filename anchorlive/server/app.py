"""FastAPI Web Studio, Live Stage, OBS Browser Source, and REST/WebSocket APIs."""
from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field

from anchorlive.config import (
    AnchorLiveConfig,
    discover_fablun_cli_key,
    get_repo_root,
    load_config,
    mask_secret,
    resolve_secret,
    save_config,
)
from anchorlive.factory import PackBuilder, PackSwapper, audit_pack, ensure_default_demos
from anchorlive.providers import FABLUN_CATALOG_HIGHLIGHTS, FablunClient
from anchorlive.runtime import LiveSessionManager
from anchorlive.templates import TemplateCompiler, get_registry


class CompileRequest(BaseModel):
    preset_id: str | None = None
    scenario_id: str | None = None
    style_id: str | None = None
    framing_id: str | None = None
    topology_id: str | None = None
    persona_id: str | None = None
    skin_id: str | None = None
    subject_prompt: str | None = None
    pack_id: str | None = None
    action_ids: list[str] | None = None
    action_pack_size: str | None = None


class BuildRequest(CompileRequest):
    dry_run: bool = False
    concurrency: int = 3


class ChatRequest(BaseModel):
    user: str = "Viewer"
    text: str = ""
    event: str = "chat"
    force_live: bool = False
    mode: str = "auto"
    clip_id: str = ""


class SelectPackRequest(BaseModel):
    pack_id: str


class ConfigUpdateRequest(BaseModel):
    image_provider: str | None = None
    image_model: str | None = None
    image_api_key: str | None = None
    image_base_url: str | None = None
    video_provider: str | None = None
    video_model: str | None = None
    video_api_key: str | None = None
    video_base_url: str | None = None
    video_resolution: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    tts_provider: str | None = None
    tts_voice: str | None = None
    tts_api_key: str | None = None


def create_app(
    *,
    packs_dir: Path | None = None,
    config_path: Path | None = None,
    auto_generate_demos: bool = True,
) -> FastAPI:
    root = get_repo_root()
    resolved_packs_dir = packs_dir or (root / "packs")
    resolved_packs_dir.mkdir(parents=True, exist_ok=True)
    web_dir = root / "web"

    cfg = load_config(config_path)
    if auto_generate_demos:
        ensure_default_demos(packs_dir=resolved_packs_dir)

    session = LiveSessionManager(cfg, packs_dir=resolved_packs_dir)
    registry = get_registry()
    compiler = TemplateCompiler(registry)
    studio_jobs: dict[str, dict[str, Any]] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if auto_generate_demos:
            ensure_default_demos(packs_dir=resolved_packs_dir)
        yield

    app = FastAPI(title="AnchorLive Studio & Runtime", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if web_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")
    app.mount("/packs", StaticFiles(directory=str(resolved_packs_dir)), name="packs")

    def _serve_html(filename: str) -> FileResponse:
        path = web_dir / filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail=f"Web asset {filename} missing")
        return FileResponse(path)

    @app.get("/", response_class=HTMLResponse)
    async def page_studio():
        return _serve_html("studio.html")

    @app.get("/stage", response_class=HTMLResponse)
    async def page_stage():
        return _serve_html("stage.html")

    @app.get("/obs", response_class=HTMLResponse)
    async def page_obs():
        return _serve_html("stage.html")

    @app.get("/api/health")
    async def api_health():
        return {
            "ok": True,
            "version": "1.0.0",
            "active_pack_id": session.active_pack_id,
            "packs_count": len(session.list_packs()),
            "presets_count": len(registry.presets),
            "actions_count": len(registry.actions),
        }

    # --- Template Matrix APIs ---

    @app.get("/api/templates/dimensions")
    async def api_dimensions():
        return registry.list_dimensions()

    @app.get("/api/templates/actions")
    async def api_actions(
        category: str | None = None,
        scenario: str | None = None,
        tier: str | None = None,
        kind: str | None = None,
        search: str | None = None,
    ):
        items = registry.list_actions(
            category=category,
            scenario=scenario,
            tier=tier,
            kind=kind,
            search=search,
        )
        return {
            "total": len(items),
            "actions": [a.model_dump() for a in items],
        }

    @app.get("/api/templates/presets")
    async def api_presets(
        scenario: str | None = None,
        style: str | None = None,
        framing: str | None = None,
        topology: str | None = None,
        search: str | None = None,
    ):
        items = registry.list_presets(
            scenario=scenario,
            style=style,
            framing=framing,
            topology=topology,
            search=search,
        )
        return {"presets": [p.model_dump() for p in items]}

    @app.post("/api/templates/compile")
    async def api_compile(req: CompileRequest):
        try:
            bp = compiler.compile(**req.model_dump())
            return bp.model_dump()
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/templates/estimate")
    async def api_estimate(req: CompileRequest):
        try:
            bp = compiler.compile(**req.model_dump())
            return {
                "pack_id": bp.pack_id,
                "cost_estimate": bp.cost_estimate.model_dump(),
            }
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- Pack Factory & QA APIs ---

    @app.get("/api/packs")
    async def api_list_packs():
        return {
            "active_pack_id": session.active_pack_id,
            "packs": session.list_packs(),
        }

    @app.get("/api/packs/{pack_id}/manifest")
    async def api_pack_manifest(pack_id: str):
        mpath = resolved_packs_dir / pack_id / "manifest.json"
        if not mpath.is_file():
            raise HTTPException(status_code=404, detail=f"Pack `{pack_id}` not found")
        return json.loads(mpath.read_text(encoding="utf-8"))

    @app.post("/api/packs/{pack_id}/qa")
    async def api_pack_qa(pack_id: str):
        pdir = resolved_packs_dir / pack_id
        if not (pdir / "manifest.json").is_file():
            raise HTTPException(status_code=404, detail=f"Pack `{pack_id}` not found")
        report = audit_pack(pdir)
        return report.model_dump()

    @app.post("/api/packs/build")
    async def api_build_pack(req: BuildRequest):
        try:
            bp = compiler.compile(
                preset_id=req.preset_id,
                scenario_id=req.scenario_id,
                style_id=req.style_id,
                framing_id=req.framing_id,
                topology_id=req.topology_id,
                persona_id=req.persona_id,
                skin_id=req.skin_id,
                subject_prompt=req.subject_prompt,
                pack_id=req.pack_id,
                action_ids=req.action_ids,
                action_pack_size=req.action_pack_size,
            )
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        builder = PackBuilder(cfg, packs_dir=resolved_packs_dir)
        job_id = f"build_{uuid.uuid4().hex[:8]}"
        studio_jobs[job_id] = {"job_id": job_id, "pack_id": bp.pack_id, "status": "running", "events": []}

        async def _progress(ev: dict) -> None:
            studio_jobs[job_id]["events"].append(ev)
            await session.broadcast({"type": "build_progress", "job_id": job_id, **ev})

        try:
            res = await builder.build(bp, dry_run=req.dry_run, concurrency=req.concurrency, on_progress=_progress)
            studio_jobs[job_id]["status"] = "done"
            return {"job_id": job_id, **res.model_dump()}
        except Exception as exc:
            studio_jobs[job_id]["status"] = "failed"
            studio_jobs[job_id]["error"] = str(exc)
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/packs/swap")
    async def api_swap_pack(
        source_pack_id: str = Form(...),
        target_pack_id: str = Form(...),
        mode: str = Form("character_swap"),
        target_object: str = Form(""),
        prompt: str = Form(""),
        resolution: str = Form("720p"),
        reference_image: UploadFile = File(...),
    ):
        uploads_dir = resolved_packs_dir / "_uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(reference_image.filename or "ref.png").suffix or ".png"
        ref_path = uploads_dir / f"{uuid.uuid4().hex[:8]}{suffix}"
        ref_path.write_bytes(await reference_image.read())

        swapper = PackSwapper(cfg, packs_dir=resolved_packs_dir)
        try:
            res = await swapper.swap_pack(
                source_pack_id=source_pack_id,
                target_pack_id=target_pack_id,
                reference_image=ref_path,
                mode=mode,
                target_object=target_object,
                prompt=prompt,
                resolution=resolution,
                on_progress=lambda ev: session.broadcast({"type": "swap_progress", **ev}),
            )
            return res.model_dump()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- Provider Status & Configuration ---

    @app.get("/api/providers/status")
    async def api_provider_status(check_balance: bool = False):
        fablun_key = resolve_secret(
            cfg.providers.video.api_key if cfg.providers.video.provider == "fablun" else cfg.providers.image.api_key,
            ("FABLUN_API_KEY",),
            check_fablun_cli=True,
        )
        fablun_cli_detected = bool(discover_fablun_cli_key())
        img_key = resolve_secret(cfg.providers.image.api_key, ("FABLUN_API_KEY", "FAL_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"), check_fablun_cli=(cfg.providers.image.provider == "fablun"))
        vid_key = resolve_secret(cfg.providers.video.api_key, ("FABLUN_API_KEY", "FAL_KEY", "WAVESPEED_API_KEY", "KLING_API_KEY", "MINIMAX_API_KEY", "VIDU_API_KEY", "GEMINI_API_KEY"), check_fablun_cli=(cfg.providers.video.provider == "fablun"))
        llm_key = resolve_secret(cfg.providers.llm.api_key, ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "LLM_API_KEY"))

        fablun_balance = None
        if check_balance and fablun_key:
            try:
                client = FablunClient(api_key=fablun_key, base_url=cfg.providers.video.base_url)
                fablun_balance = await client.get_balance()
            except Exception as exc:
                fablun_balance = {"error": str(exc)}

        img_ready = bool(img_key) or cfg.providers.image.provider == "comfyui"
        vid_ready = bool(vid_key) or cfg.providers.video.provider == "comfyui"

        return {
            "ready_for_mode2": vid_ready,
            "ready_for_mode3": img_ready and vid_ready,
            "fablun": {
                "configured": bool(fablun_key),
                "cli_key_detected": fablun_cli_detected,
                "key_preview": mask_secret(fablun_key),
                "base_url": cfg.providers.video.base_url,
                "catalog_highlights": FABLUN_CATALOG_HIGHLIGHTS,
                "balance": fablun_balance,
            },
            "image": {
                "provider": cfg.providers.image.provider,
                "model": cfg.providers.image.model,
                "base_url": cfg.providers.image.base_url,
                "configured": img_ready,
                "key_preview": mask_secret(img_key),
            },
            "video": {
                "provider": cfg.providers.video.provider,
                "model": cfg.providers.video.model,
                "base_url": cfg.providers.video.base_url,
                "resolution": cfg.providers.video.resolution,
                "configured": vid_ready,
                "key_preview": mask_secret(vid_key),
            },
            "llm": {
                "provider": cfg.providers.llm.provider,
                "model": cfg.providers.llm.model,
                "base_url": cfg.providers.llm.base_url,
                "configured": bool(llm_key) or "localhost" in cfg.providers.llm.base_url or "127.0.0.1" in cfg.providers.llm.base_url,
                "key_preview": mask_secret(llm_key),
            },
            "tts": {
                "provider": cfg.providers.tts.provider,
                "voice": cfg.providers.tts.voice,
                "configured": (
                    True
                    if cfg.providers.tts.provider == "edge_tts"
                    else bool(
                        resolve_secret(
                            cfg.providers.tts.api_key,
                            ("GEMINI_API_KEY", "GOOGLE_API_KEY") if cfg.providers.tts.provider == "gemini_tts" else ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "FISH_API_KEY", "FAL_KEY"),
                        )
                    )
                ),
            },
        }

    @app.post("/api/providers/test")
    async def api_test_providers(req: ConfigUpdateRequest | None = None):
        """Zero-spend readiness and lightweight connectivity test for configured providers."""
        vid_p = (req.video_provider if req and req.video_provider else cfg.providers.video.provider).lower().strip()
        vid_key = resolve_secret(
            (req.video_api_key if req and req.video_api_key else cfg.providers.video.api_key),
            {
                "fablun": ("FABLUN_API_KEY",),
                "fal": ("FAL_KEY", "FAL_API_KEY"),
                "wavespeed": ("WAVESPEED_API_KEY",),
                "kling": ("KLING_API_KEY",),
                "minimax": ("MINIMAX_API_KEY",),
                "vidu": ("VIDU_API_KEY",),
                "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            }.get(vid_p, ()),
            check_fablun_cli=(vid_p == "fablun"),
        )
        vid_base = (req.video_base_url if req and req.video_base_url else cfg.providers.video.base_url).strip()

        llm_p = (req.llm_provider if req and req.llm_provider else cfg.providers.llm.provider).lower().strip()
        llm_base = (req.llm_base_url if req and req.llm_base_url else cfg.providers.llm.base_url).strip()
        llm_key = resolve_secret(
            (req.llm_api_key if req and req.llm_api_key else cfg.providers.llm.api_key),
            ("GEMINI_API_KEY", "GOOGLE_API_KEY") if llm_p == "gemini" else ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "LLM_API_KEY"),
        )

        tts_p = (req.tts_provider if req and req.tts_provider else cfg.providers.tts.provider).lower().strip()
        tts_key = resolve_secret(
            (req.tts_api_key if req and req.tts_api_key else cfg.providers.tts.api_key),
            ("GEMINI_API_KEY", "GOOGLE_API_KEY")
            if tts_p == "gemini_tts"
            else ("FAL_KEY", "FAL_API_KEY")
            if tts_p == "indextts2"
            else ("ELEVENLABS_API_KEY", "FISH_API_KEY", "OPENAI_API_KEY"),
        )

        checks: list[dict[str, Any]] = []

        # 1. Video check
        if vid_p == "comfyui":
            comfy_url = (vid_base if vid_base.startswith("http") else "http://127.0.0.1:8188").rstrip("/")
            try:
                async with httpx.AsyncClient(timeout=3.0) as hc:
                    r = await hc.get(f"{comfy_url}/system_stats")
                checks.append({"layer": "video", "provider": "comfyui", "ok": r.status_code < 400, "message": f"HTTP {r.status_code} ({comfy_url})"})
            except Exception as exc:
                checks.append({"layer": "video", "provider": "comfyui", "ok": False, "message": f"无法连接本地 ComfyUI ({comfy_url}): {exc}"})
        elif vid_p == "fablun":
            if not vid_key:
                checks.append({"layer": "video", "provider": "fablun", "ok": False, "message": "未检测到 Fablun Key（可运行 npx -y fablun login 领取 $1 免费额度或粘贴 Key）"})
            else:
                try:
                    bal = await FablunClient(api_key=vid_key, base_url=vid_base or "https://fablun.com").get_balance()
                    checks.append({"layer": "video", "provider": "fablun", "ok": True, "message": f"Fablun 已连通 ({mask_secret(vid_key)}) · 余额信息: {json.dumps(bal, ensure_ascii=False)[:120]}"})
                except Exception as exc:
                    checks.append({"layer": "video", "provider": "fablun", "ok": False, "message": f"Fablun 鉴权或连接失败: {exc}"})
        elif vid_p == "gemini":
            if not vid_key:
                checks.append({"layer": "video", "provider": "gemini", "ok": False, "message": "未填入 GEMINI_API_KEY"})
            else:
                try:
                    async with httpx.AsyncClient(timeout=5.0) as hc:
                        r = await hc.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": vid_key, "pageSize": 5})
                    ok = r.status_code < 400
                    checks.append({"layer": "video", "provider": "gemini", "ok": ok, "message": f"Gemini API Key 有效 ({mask_secret(vid_key)})" if ok else f"Gemini 返回 HTTP {r.status_code}"})
                except Exception as exc:
                    checks.append({"layer": "video", "provider": "gemini", "ok": False, "message": f"Gemini 网络检测失败: {exc}"})
        else:
            checks.append({
                "layer": "video",
                "provider": vid_p,
                "ok": bool(vid_key),
                "message": f"已检测到 {vid_p} Key ({mask_secret(vid_key)})" if vid_key else f"缺少 {vid_p} API Key",
            })

        # 2. LLM check
        is_local_llm = any(h in llm_base for h in ("127.0.0.1", "localhost", "0.0.0.0"))
        if llm_p == "gemini":
            checks.append({
                "layer": "llm",
                "provider": "gemini",
                "ok": bool(llm_key),
                "message": f"已配置 Gemini LLM Key ({mask_secret(llm_key)})" if llm_key else "未填 LLM Key（将使用人设兜底台词，也可复用 GEMINI_API_KEY）",
            })
        elif is_local_llm:
            checks.append({"layer": "llm", "provider": llm_p, "ok": True, "message": f"本地端点已配置 ({llm_base})"})
        else:
            checks.append({
                "layer": "llm",
                "provider": llm_p,
                "ok": bool(llm_key),
                "message": f"已配置 LLM Key ({mask_secret(llm_key)})" if llm_key else "未填 LLM Key（可选：留空将使用人设兜底文案）",
            })

        # 3. TTS check
        if tts_p == "edge_tts":
            checks.append({"layer": "tts", "provider": "edge_tts", "ok": True, "message": "Edge-TTS 免费零 Key 就绪"})
        elif tts_p == "gemini_tts":
            eff_tts_key = tts_key or (vid_key if vid_p == "gemini" else "")
            checks.append({
                "layer": "tts",
                "provider": "gemini_tts",
                "ok": bool(eff_tts_key),
                "message": f"Gemini TTS Key 就绪 ({mask_secret(eff_tts_key)})" if eff_tts_key else "缺少 GEMINI_API_KEY",
            })
        else:
            checks.append({
                "layer": "tts",
                "provider": tts_p,
                "ok": bool(tts_key),
                "message": f"已配置 {tts_p} Key ({mask_secret(tts_key)})" if tts_key else f"缺少 {tts_p} API Key",
            })

        video_ok = any(c["layer"] == "video" and c["ok"] for c in checks)
        return {"ok": video_ok, "checks": checks}

    @app.post("/api/config")
    async def api_update_config(req: ConfigUpdateRequest):
        if req.image_provider is not None:
            cfg.providers.image.provider = req.image_provider
        if req.image_model is not None:
            cfg.providers.image.model = req.image_model
        if req.image_api_key is not None and req.image_api_key.strip():
            cfg.providers.image.api_key = req.image_api_key.strip()
        if req.image_base_url is not None:
            cfg.providers.image.base_url = req.image_base_url
        if req.video_provider is not None:
            cfg.providers.video.provider = req.video_provider
        if req.video_model is not None:
            cfg.providers.video.model = req.video_model
        if req.video_api_key is not None and req.video_api_key.strip():
            cfg.providers.video.api_key = req.video_api_key.strip()
        if req.video_base_url is not None:
            cfg.providers.video.base_url = req.video_base_url
        if req.video_resolution is not None:
            cfg.providers.video.resolution = req.video_resolution
        if req.llm_provider is not None:
            cfg.providers.llm.provider = req.llm_provider
        if req.llm_model is not None:
            cfg.providers.llm.model = req.llm_model
        if req.llm_base_url is not None:
            cfg.providers.llm.base_url = req.llm_base_url
        if req.llm_api_key is not None and req.llm_api_key.strip():
            cfg.providers.llm.api_key = req.llm_api_key.strip()
        if req.tts_provider is not None:
            cfg.providers.tts.provider = req.tts_provider
        if req.tts_voice is not None:
            cfg.providers.tts.voice = req.tts_voice
        if req.tts_api_key is not None and req.tts_api_key.strip():
            cfg.providers.tts.api_key = req.tts_api_key.strip()

        save_config(cfg, config_path)
        return {"ok": True, "status": await api_provider_status(check_balance=False)}

    # --- Live Runtime APIs ---

    @app.get("/api/live/state")
    async def api_live_state():
        return session.get_state_snapshot()

    @app.post("/api/live/select")
    async def api_live_select(req: SelectPackRequest):
        try:
            manifest = session.select_pack(req.pack_id)
            await session.broadcast({"type": "pack_selected", "pack_id": manifest.pack_id})
            return {"ok": True, "manifest": manifest.model_dump()}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/live/chat")
    async def api_live_chat(req: ChatRequest):
        try:
            res = await session.handle_danmaku(
                user=req.user,
                text=req.text,
                event=req.event,
                force_live=req.force_live,
                mode=req.mode,
                clip_id=req.clip_id,
            )
            return res
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/live/event")
    async def api_live_event(req: ChatRequest):
        return await api_live_chat(req)

    # --- WebSockets ---

    @app.websocket("/ws/studio")
    async def ws_studio(websocket: WebSocket):
        await websocket.accept()
        session.ws_clients.add(websocket)
        try:
            await websocket.send_json({"type": "hello", **session.get_state_snapshot()})
            while True:
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text("pong")
        except WebSocketDisconnect:
            session.ws_clients.discard(websocket)

    @app.websocket("/ws/danmaku")
    async def ws_danmaku(websocket: WebSocket):
        """Standard JSON danmaku ingest endpoint compatible with external platform relays."""
        await websocket.accept()
        try:
            while True:
                raw = await websocket.receive_text()
                data = json.loads(raw)
                res = await session.handle_danmaku(
                    user=str(data.get("user") or "Viewer"),
                    text=str(data.get("text") or ""),
                    event=str(data.get("event") or "chat"),
                    force_live=bool(data.get("force_live", False)),
                    mode=str(data.get("mode") or "auto"),
                    clip_id=str(data.get("clip_id") or ""),
                )
                await websocket.send_json(res)
        except WebSocketDisconnect:
            pass

    return app


app = create_app()
