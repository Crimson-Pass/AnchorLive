"""Live stream session runtime: danmaku moderation, instant intent routing, and async live-reply pipeline."""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from anchorlive.config import AnchorLiveConfig, get_repo_root, resolve_secret
from anchorlive.factory.qa import ffprobe_media, has_audio_stream, normalize_clip
from anchorlive.providers import (
    ProviderError,
    build_llm_provider,
    build_tts_provider,
    build_video_provider,
)
from anchorlive.templates.registry import get_registry
from anchorlive.templates.schema import AnchorGraphManifest, InstantClipSpec, PersonaSpec


class LiveSessionManager:
    """Coordinates active pack, moderation, instant intent hits, and live video replies."""

    def __init__(
        self,
        cfg: AnchorLiveConfig,
        *,
        packs_dir: Path | None = None,
    ) -> None:
        self.cfg = cfg
        self.packs_dir = packs_dir or (get_repo_root() / "packs")
        self.registry = get_registry()
        self.active_pack_id: str = cfg.server.default_pack
        self.active_manifest: AnchorGraphManifest | None = None
        self.active_persona: PersonaSpec | None = None
        self.history: list[dict[str, str]] = []
        self.recent_events: deque[dict[str, Any]] = deque(maxlen=40)
        self.warmup_cursor: int = 0
        self.demo_reply_cursor: int = 0
        self.last_instant_clip_id: str = ""
        self.ws_clients: set[Any] = set()
        self._load_pack_if_available(self.active_pack_id)

    def _load_pack_if_available(self, pack_id: str) -> AnchorGraphManifest | None:
        p = self.packs_dir / pack_id / "manifest.json"
        if not p.is_file():
            # Pick first available pack if default isn't generated yet
            if self.packs_dir.is_dir():
                for sub in sorted(self.packs_dir.iterdir()):
                    cand = sub / "manifest.json"
                    if cand.is_file():
                        p = cand
                        pack_id = sub.name
                        break
        if not p.is_file():
            self.active_manifest = None
            return None
        manifest = AnchorGraphManifest.model_validate(json.loads(p.read_text(encoding="utf-8")))
        self.active_pack_id = manifest.pack_id
        self.active_manifest = manifest
        self.active_persona = self.registry.personas.get(manifest.persona_id)
        return manifest

    def list_packs(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.packs_dir.is_dir():
            return out
        for sub in sorted(self.packs_dir.iterdir()):
            mpath = sub / "manifest.json"
            if not mpath.is_file():
                continue
            try:
                m = AnchorGraphManifest.model_validate(json.loads(mpath.read_text(encoding="utf-8")))
                total_sec = (
                    sum(n.duration_sec for n in m.idle_nodes)
                    + sum(d.duration_sec for d in m.dock_transitions)
                    + (m.wait_listen.duration_sec if m.wait_listen else 0.0)
                    + sum(i.duration_sec for i in m.instant_clips)
                )
                out.append(
                    {
                        "pack_id": m.pack_id,
                        "title": m.title,
                        "scenario_id": m.scenario_id,
                        "style_id": m.style_id,
                        "framing_id": m.framing_id,
                        "topology_id": m.topology_id,
                        "persona_id": m.persona_id,
                        "skin_id": m.skin_id,
                        "ratio": m.ratio,
                        "width": m.width,
                        "height": m.height,
                        "is_demo": m.is_demo,
                        "render_engine": m.render_engine or ("offline_preview" if m.is_demo else "custom_ai"),
                        "total_duration_sec": round(total_sec, 1),
                        "qa_passed": m.qa_passed,
                        "qa_max_mad": m.qa_max_mad,
                        "idle_count": len(m.idle_nodes),
                        "instant_count": len(m.instant_clips),
                        "thumb_url": (m.anchors.get("F_home").image_url if m.anchors.get("F_home") else ""),
                    }
                )
            except Exception:
                continue
        return out

    def select_pack(self, pack_id: str) -> AnchorGraphManifest:
        p = self.packs_dir / pack_id / "manifest.json"
        if not p.is_file():
            raise FileNotFoundError(f"Pack `{pack_id}` not found at {p}")
        manifest = AnchorGraphManifest.model_validate(json.loads(p.read_text(encoding="utf-8")))
        self.active_pack_id = manifest.pack_id
        self.active_manifest = manifest
        self.active_persona = self.registry.personas.get(manifest.persona_id)
        self.history.clear()
        self.last_instant_clip_id = ""
        return manifest

    async def broadcast(self, event: dict[str, Any]) -> None:
        self.recent_events.appendleft(event)
        dead = []
        for ws in list(self.ws_clients):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for d in dead:
            self.ws_clients.discard(d)

    def _is_blocked(self, text: str) -> bool:
        if not self.active_persona:
            return False
        for pat in self.active_persona.blocked_patterns:
            try:
                if re.search(pat, text, flags=re.IGNORECASE):
                    return True
            except re.error:
                continue
        return False

    def _classify_gift_tier(self, text: str) -> str:
        if re.search(r"(嘉年华|火箭|跑车|游艇|宇宙|galaxy|universe|lion)", text, flags=re.IGNORECASE):
            return "mega"
        if re.search(r"(墨镜|香水|棒棒糖|皇冠|castle|crown)", text, flags=re.IGNORECASE):
            return "medium"
        return "small"

    def _pick_variant(self, candidates: list[InstantClipSpec]) -> InstantClipSpec | None:
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        # Advance sequentially past last_instant_clip_id so repeated triggers alternate naturally
        ids = [c.id for c in candidates]
        if self.last_instant_clip_id in ids:
            idx = (ids.index(self.last_instant_clip_id) + 1) % len(candidates)
            return candidates[idx]
        return candidates[0]

    def _match_instant_clip(self, event_type: str, text: str) -> InstantClipSpec | None:
        if not self.active_manifest:
            return None
        # Exact event match for gift / follow / cta triggers (with gift_tier preference)
        if event_type == "gift":
            tier = self._classify_gift_tier(text)
            gift_clips = [c for c in self.active_manifest.instant_clips if c.event == "gift" or c.intent == "gift"]
            tiered = [c for c in gift_clips if c.gift_tier == tier]
            if tiered:
                return self._pick_variant(tiered)
            if gift_clips:
                return self._pick_variant(gift_clips)
        if event_type in {"follow", "cta"}:
            ev_clips = [c for c in self.active_manifest.instant_clips if c.event == event_type or c.intent == event_type]
            if ev_clips:
                return self._pick_variant(ev_clips)
        regex_hits: list[InstantClipSpec] = []
        for c in self.active_manifest.instant_clips:
            if not c.pattern:
                continue
            try:
                if re.search(c.pattern, text, flags=re.IGNORECASE):
                    regex_hits.append(c)
            except re.error:
                continue
        if regex_hits:
            return self._pick_variant(regex_hits)
        return None

    def _has_live_video_key(self) -> bool:
        vc = self.cfg.providers.video
        p = vc.provider.lower().strip()
        if p == "comfyui":
            return True
        if p == "fablun":
            return bool(resolve_secret(vc.api_key, ("FABLUN_API_KEY",), check_fablun_cli=True))
        env_map = {
            "fal": ("FAL_KEY", "FAL_API_KEY"),
            "wavespeed": ("WAVESPEED_API_KEY",),
            "kling": ("KLING_API_KEY",),
            "minimax": ("MINIMAX_API_KEY",),
            "vidu": ("VIDU_API_KEY",),
            "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        }
        return bool(resolve_secret(vc.api_key, env_map.get(p, ())))

    def _has_live_llm_key(self) -> bool:
        lc = self.cfg.providers.llm
        if lc.provider == "gemini":
            return bool(resolve_secret(lc.api_key, ("GEMINI_API_KEY", "GOOGLE_API_KEY")))
        is_local = any(h in lc.base_url for h in ("127.0.0.1", "localhost", "0.0.0.0"))
        if is_local:
            return True
        return bool(resolve_secret(lc.api_key, ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "LLM_API_KEY")))

    def _build_instant_payload(
        self,
        *,
        req_id: str,
        clean_user: str,
        clean_text: str,
        event: str,
        hit: InstantClipSpec,
        mode: str = "instant_preset",
        reply_text: str | None = None,
        upgrade_hint: str = "",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": "instant_action",
            "request_id": req_id,
            "user": clean_user,
            "input_text": clean_text,
            "event": event,
            "intent": hit.intent,
            "clip_id": hit.id,
            "clip_url": hit.clip_url,
            "start_anchor": hit.start_anchor,
            "end_anchor": hit.end_anchor,
            "duration_sec": hit.duration_sec,
            "reply_text": reply_text if reply_text is not None else hit.text,
            "mode": mode,
            "ts": round(time.time(), 2),
        }
        if upgrade_hint:
            payload["upgrade_hint"] = upgrade_hint
        return payload

    async def handle_danmaku(
        self,
        *,
        user: str = "Viewer",
        text: str = "",
        event: str = "chat",
        force_live: bool = False,
        mode: str = "auto",
        clip_id: str = "",
    ) -> dict[str, Any]:
        manifest = self.active_manifest or self._load_pack_if_available(self.active_pack_id)
        if not manifest:
            raise RuntimeError("No active character pack loaded. Generate demo packs or build a pack first.")

        clean_text = text.strip()
        clean_user = (user or "Viewer").strip()[:32]
        req_id = f"turn_{uuid.uuid4().hex[:10]}"
        norm_mode = (mode or "auto").strip().lower()

        # 1. Moderation check
        if clean_text and self._is_blocked(clean_text):
            troll_line = self.active_persona.troll_reply if self.active_persona else "咱们聊点开心的嘛～"
            payload = {
                "type": "moderation_blocked",
                "request_id": req_id,
                "user": clean_user,
                "input_text": clean_text,
                "reply_text": troll_line,
                "mode": "filtered",
                "ts": round(time.time(), 2),
            }
            await self.broadcast(payload)
            return payload

        # 1.5 Explicit preset clip_id trigger (rotates cleanly across same-intent variants if available)
        if clip_id and manifest.instant_clips:
            explicit = next((c for c in manifest.instant_clips if c.id == clip_id), None)
            if explicit is None:
                explicit = next((c for c in manifest.instant_clips if c.id.startswith(f"{clip_id}_")), None)
            if explicit is not None:
                siblings = [c for c in manifest.instant_clips if c.intent == explicit.intent]
                chosen = self._pick_variant(siblings) or explicit
                self.last_instant_clip_id = chosen.id
                payload = self._build_instant_payload(
                    req_id=req_id,
                    clean_user=clean_user,
                    clean_text=clean_text,
                    event=event,
                    hit=chosen,
                    mode="instant_preset",
                )
                await self.broadcast(payload)
                return payload

        # 2. Instant clip check:
        #    - preset_only: match preset first, otherwise fallback to a rotating preset instant clip (zero model call)
        #    - auto: match preset unless force_live
        #    - live_model: only fast-path explicit gift/follow/cta events unless force_live
        if not force_live:
            if norm_mode == "live_model":
                hit = self._match_instant_clip(event, clean_text) if event in {"gift", "follow", "cta"} else None
            else:
                hit = self._match_instant_clip(event, clean_text)
            if hit is not None:
                self.last_instant_clip_id = hit.id
                payload = self._build_instant_payload(
                    req_id=req_id,
                    clean_user=clean_user,
                    clean_text=clean_text,
                    event=event,
                    hit=hit,
                    mode="instant_preset",
                )
                await self.broadcast(payload)
                return payload

        if norm_mode == "preset_only" and not force_live:
            persona = self.active_persona
            if manifest.instant_clips:
                pick = manifest.instant_clips[self.demo_reply_cursor % len(manifest.instant_clips)]
            else:
                idle0 = manifest.idle_nodes[0]
                pick = InstantClipSpec(
                    id=idle0.id,
                    intent="preset_fallback",
                    event="chat",
                    clip_url=idle0.clip_url,
                    start_anchor=idle0.start_anchor,
                    end_anchor=idle0.end_anchor,
                    duration_sec=idle0.duration_sec,
                    text="",
                )
            self.demo_reply_cursor += 1
            if persona and persona.warmup_topics:
                line = persona.warmup_topics[self.warmup_cursor % len(persona.warmup_topics)]
                self.warmup_cursor += 1
                reply_line = (
                    f"Love that, {clean_user}! {line}"
                    if persona.language == "en"
                    else f"收到{clean_user}的弹幕啦～{line}"
                )
            else:
                reply_line = pick.text or f"收到 {clean_user} 的消息啦～"
            payload = self._build_instant_payload(
                req_id=req_id,
                clean_user=clean_user,
                clean_text=clean_text,
                event=event,
                hit=pick,
                mode="preset_fallback",
                reply_text=reply_line,
                upgrade_hint=(
                    "当前为模式 1（纯预设零模型体验）。点击顶部中间「连接模型」填入 Fablun 或自备视频模型 Key，"
                    "即可切到模式 2 解锁任意弹幕实时 AI 回复！"
                ),
            )
            await self.broadcast(payload)
            return payload

        # 3. Live reply generation path (or demo simulated live reply if keys absent)
        await self.broadcast(
            {
                "type": "live_thinking",
                "request_id": req_id,
                "user": clean_user,
                "input_text": clean_text,
                "ts": round(time.time(), 2),
            }
        )

        t0 = time.perf_counter()
        reply_text = await self._generate_reply_text(clean_user, clean_text)
        live_clip_info = await self._produce_live_clip(req_id, manifest, reply_text)

        payload = {
            "type": "live_reply",
            "request_id": req_id,
            "user": clean_user,
            "input_text": clean_text,
            "reply_text": reply_text,
            "clip_url": live_clip_info["clip_url"],
            "start_anchor": live_clip_info["start_anchor"],
            "end_anchor": live_clip_info["end_anchor"],
            "duration_sec": live_clip_info["duration_sec"],
            "mode": live_clip_info["mode"],
            "needs_video_key": not self._has_live_video_key(),
            "latency_sec": round(time.perf_counter() - t0, 2),
            "ts": round(time.time(), 2),
        }
        self.history.append({"role": "user", "content": f"{clean_user}: {clean_text}"})
        self.history.append({"role": "assistant", "content": reply_text})
        self.history = self.history[-12:]
        await self.broadcast(payload)
        return payload

    async def _generate_reply_text(self, user: str, text: str) -> str:
        persona = self.active_persona
        if self._has_live_llm_key() and persona is not None:
            try:
                llm = build_llm_provider(self.cfg)
                out = await llm.generate_reply(
                    system_prompt=persona.system_prompt,
                    user_message=f"观众 {user} 说：{text or '你好呀'}",
                    history=self.history,
                    max_tokens=100,
                )
                if out:
                    return out.strip()
            except Exception:
                pass

        # Offline zero-key fallback conversational reply using persona warmup / echo
        if persona and persona.warmup_topics:
            line = persona.warmup_topics[self.warmup_cursor % len(persona.warmup_topics)]
            self.warmup_cursor += 1
            if text:
                if persona.language == "en":
                    return f"Love that comment, {user}! {line}"
                return f"收到{user}的弹幕啦～{line}"
            return line
        return f"收到 {user} 的消息啦，谢谢陪伴喔～"

    async def _produce_live_clip(
        self,
        req_id: str,
        manifest: AnchorGraphManifest,
        reply_text: str,
    ) -> dict[str, Any]:
        # Real cloud/local video generation when configured
        if self._has_live_video_key():
            try:
                return await self._render_real_live_clip(req_id, manifest, reply_text)
            except ProviderError:
                if not self.cfg.live.auto_fallback_to_demo_reply:
                    raise
            except Exception:
                if not self.cfg.live.auto_fallback_to_demo_reply:
                    raise

        # Zero-key simulated live reply (uses pack's F_listen -> F_home demo clip + optional Edge-TTS audio)
        if manifest.demo_live_replies:
            entry = manifest.demo_live_replies[self.demo_reply_cursor % len(manifest.demo_live_replies)]
            self.demo_reply_cursor += 1
            return {
                "clip_url": entry["clip_url"],
                "start_anchor": manifest.listen_anchor if manifest.listen_anchor in manifest.anchors else manifest.primary_anchor,
                "end_anchor": manifest.primary_anchor,
                "duration_sec": float(entry.get("duration_sec") or 2.8),
                "mode": "demo_simulated_live",
            }

        # Fallback to first instant clip or first idle node
        if manifest.instant_clips:
            ic = manifest.instant_clips[0]
            return {
                "clip_url": ic.clip_url,
                "start_anchor": ic.start_anchor,
                "end_anchor": ic.end_anchor,
                "duration_sec": ic.duration_sec,
                "mode": "fallback_instant",
            }
        idle0 = manifest.idle_nodes[0]
        return {
            "clip_url": idle0.clip_url,
            "start_anchor": idle0.start_anchor,
            "end_anchor": idle0.end_anchor,
            "duration_sec": idle0.duration_sec,
            "mode": "fallback_idle",
        }

    async def _render_real_live_clip(
        self,
        req_id: str,
        manifest: AnchorGraphManifest,
        reply_text: str,
    ) -> dict[str, Any]:
        pack_dir = self.packs_dir / manifest.pack_id
        live_dir = pack_dir / "live_cache"
        live_dir.mkdir(parents=True, exist_ok=True)

        listen_id = manifest.listen_anchor if manifest.listen_anchor in manifest.anchors else manifest.primary_anchor
        home_id = manifest.primary_anchor

        def _anchor_path(aid: str) -> Path:
            rel = manifest.anchors[aid].image_url.lstrip("/")
            prefix = f"packs/{manifest.pack_id}/"
            if rel.startswith(prefix):
                rel = rel[len(prefix) :]
            return pack_dir / rel

        first_png = _anchor_path(listen_id)
        last_png = _anchor_path(home_id)

        tts_p = build_tts_provider(self.cfg)
        vid_p = build_video_provider(self.cfg)

        wav_path = live_dir / f"{req_id}.wav"
        voice = self.active_persona.voice_presets.edge_tts if self.active_persona else ""
        ref_audio = Path(self.cfg.providers.tts.ref_audio_path) if self.cfg.providers.tts.ref_audio_path else None
        emo_audio = Path(self.cfg.providers.tts.emo_audio_path) if self.cfg.providers.tts.emo_audio_path else None

        scenario = self.registry.scenarios.get(manifest.scenario_id)
        style = self.registry.styles.get(manifest.style_id)
        prompt_tpl = scenario.live_reply_prompt_template if scenario else (
            "Starting from the attentive lean-in pose, the host speaks naturally and warmly, returning to the relaxed ending pose."
        )
        style_suf = style.video_consistency_suffix if style else ""
        raw_mp4 = live_dir / f"_raw_{req_id}.mp4"
        final_mp4 = live_dir / f"{req_id}.mp4"

        await vid_p.generate_video(
            prompt=(
                f"{prompt_tpl} Speak directly with natural synced lip movements saying: \"{reply_text}\". {style_suf}"
            ),
            first_frame=first_png,
            last_frame=last_png,
            output_path=raw_mp4,
            duration_sec=5.0,
            resolution=self.cfg.providers.video.resolution or "480p",
            ratio=manifest.ratio,
            generate_audio=True,
        )
        normalize_clip(raw_mp4, final_mp4, keep_audio=True)
        raw_mp4.unlink(missing_ok=True)

        # Fallback to TTS muxing only if video provider omitted native speech audio
        if not has_audio_stream(final_mp4):
            from anchorlive.factory.builder import PackBuilder

            await tts_p.synthesize(
                text=reply_text,
                output_path=wav_path,
                voice=voice,
                ref_audio_path=ref_audio if ref_audio and ref_audio.is_file() else None,
                emo_audio_path=emo_audio if emo_audio and emo_audio.is_file() else None,
            )
            PackBuilder._mux_audio(final_mp4, wav_path)
        info = ffprobe_media(final_mp4)
        dur = round(float((info.get("format") or {}).get("duration") or 5.0), 3)
        return {
            "clip_url": f"/packs/{manifest.pack_id}/live_cache/{req_id}.mp4",
            "start_anchor": listen_id,
            "end_anchor": home_id,
            "duration_sec": dur,
            "mode": f"live_{self.cfg.providers.video.provider}",
        }

    def get_state_snapshot(self) -> dict[str, Any]:
        return {
            "active_pack_id": self.active_pack_id,
            "manifest": self.active_manifest.model_dump() if self.active_manifest else None,
            "persona": self.active_persona.model_dump() if self.active_persona else None,
            "recent_events": list(self.recent_events)[:12],
            "has_live_video_key": self._has_live_video_key(),
            "has_live_llm_key": self._has_live_llm_key(),
            "video_provider": self.cfg.providers.video.provider,
            "video_model": self.cfg.providers.video.model,
            "llm_model": self.cfg.providers.llm.model,
        }
