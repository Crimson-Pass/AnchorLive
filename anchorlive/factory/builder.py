"""PackBuilder & PackSwapper: compile blueprints into resumable, QA-verified anchor-graph packs."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Awaitable, Callable

from pydantic import BaseModel

from anchorlive.config import AnchorLiveConfig, get_repo_root
from anchorlive.providers import (
    ImageProvider,
    TTSProvider,
    VideoProvider,
    build_image_provider,
    build_tts_provider,
    build_video_provider,
)
from anchorlive.templates.schema import (
    AnchorGraphManifest,
    AnchorSpec,
    CompiledBlueprint,
    DockEdgeEntry,
    IdleNodeEntry,
    InstantClipSpec,
    MotionClipEntry,
)
from .qa import audit_pack, extract_frame, ffprobe_media, has_audio_stream, normalize_clip

ProgressCallback = Callable[[dict], Awaitable[None] | None]


class BuildResult(BaseModel):
    pack_id: str
    pack_dir: str
    dry_run: bool
    manifest_path: str
    qa_passed: bool = False
    max_mad: float = 0.0
    clips_built: int = 0
    blueprint_summary: dict


async def _emit(cb: ProgressCallback | None, event: dict) -> None:
    if cb is None:
        return
    res = cb(event)
    if asyncio.iscoroutine(res):
        await res


class PackBuilder:
    """Executes a CompiledBlueprint using configured Image/Video/TTS providers."""

    def __init__(
        self,
        cfg: AnchorLiveConfig,
        *,
        packs_dir: Path | None = None,
        image_provider: ImageProvider | None = None,
        video_provider: VideoProvider | None = None,
        tts_provider: TTSProvider | None = None,
    ) -> None:
        self.cfg = cfg
        self.packs_dir = packs_dir or (get_repo_root() / "packs")
        self.image_provider = image_provider
        self.video_provider = video_provider
        self.tts_provider = tts_provider

    def _get_image(self) -> ImageProvider:
        return self.image_provider or build_image_provider(self.cfg)

    def _get_video(self) -> VideoProvider:
        return self.video_provider or build_video_provider(self.cfg)

    def _get_tts(self) -> TTSProvider:
        return self.tts_provider or build_tts_provider(self.cfg)

    async def build(
        self,
        blueprint: CompiledBlueprint,
        *,
        user_reference_image: Path | None = None,
        dry_run: bool = False,
        concurrency: int = 3,
        on_progress: ProgressCallback | None = None,
    ) -> BuildResult:
        pack_dir = self.packs_dir / blueprint.pack_id
        anchors_dir = pack_dir / "anchors"
        clips_dir = pack_dir / "clips"
        audio_dir = pack_dir / "audio"
        pack_dir.mkdir(parents=True, exist_ok=True)
        anchors_dir.mkdir(parents=True, exist_ok=True)
        clips_dir.mkdir(parents=True, exist_ok=True)
        audio_dir.mkdir(parents=True, exist_ok=True)

        (pack_dir / "blueprint.json").write_text(blueprint.model_dump_json(indent=2), encoding="utf-8")

        summary = {
            "pack_id": blueprint.pack_id,
            "anchors": [a.id for a in blueprint.anchors],
            "clips": [c.id for c in blueprint.clips],
            "cost_estimate": blueprint.cost_estimate.model_dump(),
        }

        if dry_run:
            await _emit(on_progress, {"stage": "dry_run_complete", "pack_id": blueprint.pack_id, "summary": summary})
            return BuildResult(
                pack_id=blueprint.pack_id,
                pack_dir=str(pack_dir),
                dry_run=True,
                manifest_path=str(pack_dir / "blueprint.json"),
                clips_built=0,
                blueprint_summary=summary,
            )

        img_p = self._get_image()
        vid_p = self._get_video()
        tts_p = self._get_tts()

        cache_path = pack_dir / "build_cache.json"
        cache: dict = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else {"anchors": {}, "clips": {}}

        # Step 1: Generate or derive anchor images sequentially (F_home first, then derived anchors)
        anchor_files: dict[str, Path] = {}
        anchor_specs: dict[str, AnchorSpec] = {}

        for anchor in blueprint.anchors:
            out_png = anchors_dir / f"{anchor.id}.png"
            if out_png.is_file() and anchor.id in cache.get("anchors", {}):
                anchor_files[anchor.id] = out_png
            else:
                await _emit(on_progress, {"stage": "anchor_start", "anchor_id": anchor.id})
                ref_img: Path | None = None
                if anchor.derive_from and anchor.derive_from in anchor_files:
                    ref_img = anchor_files[anchor.derive_from]
                elif anchor.id == "F_home" and user_reference_image is not None:
                    ref_img = user_reference_image

                await img_p.generate_image(
                    prompt=anchor.prompt,
                    output_path=out_png,
                    width=anchor.width,
                    height=anchor.height,
                    ratio=anchor.ratio,
                    negative_prompt=anchor.negative_prompt,
                    reference_image=ref_img,
                )
                anchor_files[anchor.id] = out_png
                cache.setdefault("anchors", {})[anchor.id] = str(out_png)
                cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
                await _emit(on_progress, {"stage": "anchor_done", "anchor_id": anchor.id})

            anchor_specs[anchor.id] = AnchorSpec(
                id=anchor.id,
                image_url=f"/packs/{blueprint.pack_id}/anchors/{anchor.id}.png",
                width=anchor.width,
                height=anchor.height,
            )

        # Step 2: Generate clips concurrently
        sem = asyncio.Semaphore(max(1, concurrency))

        async def _build_clip(clip) -> tuple[str, Path, float]:
            out_mp4 = clips_dir / f"{clip.id}.mp4"
            if out_mp4.is_file() and clip.id in cache.get("clips", {}):
                dur = float(cache["clips"][clip.id].get("duration_sec") or clip.duration_sec)
                return clip.id, out_mp4, dur

            async with sem:
                await _emit(on_progress, {"stage": "clip_start", "clip_id": clip.id, "kind": clip.kind})
                raw_mp4 = clips_dir / f"_raw_{clip.id}.mp4"
                gen_prompt = clip.prompt
                if not clip.muted and clip.speech_text and clip.speech_text not in gen_prompt:
                    gen_prompt = (
                        f"{gen_prompt} Speak naturally with synced lip movements saying: \"{clip.speech_text}\""
                    )
                await vid_p.generate_video(
                    prompt=gen_prompt,
                    first_frame=anchor_files[clip.start_anchor],
                    last_frame=anchor_files[clip.end_anchor],
                    output_path=raw_mp4,
                    duration_sec=clip.duration_sec,
                    resolution=blueprint.framing.h3_resolution,
                    ratio=blueprint.framing.ratio,
                    generate_audio=not clip.muted,
                )
                normalize_clip(raw_mp4, out_mp4, keep_audio=not clip.muted)
                raw_mp4.unlink(missing_ok=True)

                # Fallback to TTS muxing ONLY if the video provider returned a silent stream
                if not clip.muted and clip.speech_text and not has_audio_stream(out_mp4):
                    wav_path = audio_dir / f"{clip.id}.wav"
                    try:
                        voice = blueprint.persona.voice_presets.edge_tts
                        await tts_p.synthesize(text=clip.speech_text, output_path=wav_path, voice=voice)
                        self._mux_audio(out_mp4, wav_path)
                    except Exception:
                        pass

                info = ffprobe_media(out_mp4)
                dur = round(float((info.get("format") or {}).get("duration") or clip.duration_sec), 3)
                cache.setdefault("clips", {})[clip.id] = {"duration_sec": dur}
                cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
                await _emit(on_progress, {"stage": "clip_done", "clip_id": clip.id, "duration_sec": dur})
                return clip.id, out_mp4, dur

        built_results = await asyncio.gather(*(_build_clip(c) for c in blueprint.clips))
        dur_map = {cid: dur for cid, _, dur in built_results}

        # Step 3: Emit manifest.json
        idle_nodes: list[IdleNodeEntry] = []
        dock_edges: list[DockEdgeEntry] = []
        wait_listen: MotionClipEntry | None = None
        instant_clips: list[InstantClipSpec] = []

        for c in blueprint.clips:
            rel_url = f"/packs/{blueprint.pack_id}/clips/{c.id}.mp4"
            dur = dur_map.get(c.id, c.duration_sec)
            if c.kind == "idle":
                idle_nodes.append(
                    IdleNodeEntry(
                        id=c.id,
                        label=c.label_zh,
                        role="thinking" if c.role == "thinking" else "idle",
                        tier=c.tier,
                        weight=c.weight,
                        cooldown_sec=c.cooldown_sec,
                        clip_url=rel_url,
                        start_anchor=c.start_anchor,
                        end_anchor=c.end_anchor,
                        duration_sec=dur,
                    )
                )
            elif c.kind == "dock":
                dock_edges.append(
                    DockEdgeEntry(
                        id=c.id,
                        from_anchor=c.start_anchor,
                        to_anchor=c.end_anchor,
                        clip_url=rel_url,
                        duration_sec=dur,
                    )
                )
            elif c.kind == "wait":
                wait_listen = MotionClipEntry(
                    id=c.id,
                    kind="wait",
                    clip_url=rel_url,
                    start_anchor=c.start_anchor,
                    end_anchor=c.end_anchor,
                    duration_sec=dur,
                    muted=True,
                )
            elif c.kind == "instant":
                instant_clips.append(
                    InstantClipSpec(
                        id=c.id,
                        event=c.event or "chat",
                        intent=c.intent,
                        gift_tier=c.gift_tier,
                        pattern=c.pattern,
                        text=c.speech_text,
                        clip_url=rel_url,
                        start_anchor=c.start_anchor,
                        end_anchor=c.end_anchor,
                        duration_sec=dur,
                    )
                )

        manifest = AnchorGraphManifest(
            pack_id=blueprint.pack_id,
            title=blueprint.persona.name_zh,
            scenario_id=blueprint.scenario.id,
            style_id=blueprint.style.id,
            framing_id=blueprint.framing.id,
            topology_id=blueprint.topology.id,
            persona_id=blueprint.persona.id,
            skin_id=blueprint.skin.id,
            ratio=blueprint.framing.ratio,
            width=blueprint.framing.width,
            height=blueprint.framing.height,
            is_demo=False,
            anchors=anchor_specs,
            idle_nodes=idle_nodes,
            dock_transitions=dock_edges,
            wait_listen=wait_listen,
            instant_clips=instant_clips,
        )
        manifest_path = pack_dir / "manifest.json"
        manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

        qa_report = audit_pack(pack_dir)
        await _emit(on_progress, {"stage": "qa_done", "passed": qa_report.passed, "max_mad": qa_report.max_observed_mad})

        return BuildResult(
            pack_id=blueprint.pack_id,
            pack_dir=str(pack_dir),
            dry_run=False,
            manifest_path=str(manifest_path),
            qa_passed=qa_report.passed,
            max_mad=qa_report.max_observed_mad,
            clips_built=len(built_results),
            blueprint_summary=summary,
        )

    @staticmethod
    def _mux_audio(mp4_path: Path, wav_path: Path) -> None:
        from anchorlive.config import find_ffmpeg_binary
        import subprocess

        ffmpeg = find_ffmpeg_binary("ffmpeg")
        info = ffprobe_media(mp4_path)
        vid_dur = float((info.get("format") or {}).get("duration") or 0.0)
        tmp = mp4_path.with_suffix(".mux.mp4")
        cmd = [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-i",
            str(wav_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-af",
            "apad",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
        ]
        if vid_dur > 0:
            cmd += ["-t", f"{vid_dur:.3f}"]
        else:
            cmd += ["-shortest"]
        cmd += ["-movflags", "+faststart", str(tmp)]
        subprocess.run(cmd, check=True)
        tmp.replace(mp4_path)


class PackSwapper:
    """Re-skin any existing AnchorGraph pack with 1 photo via Fablun H3 Pro Swap."""

    def __init__(
        self,
        cfg: AnchorLiveConfig,
        *,
        packs_dir: Path | None = None,
        video_provider: VideoProvider | None = None,
    ) -> None:
        self.cfg = cfg
        self.packs_dir = packs_dir or (get_repo_root() / "packs")
        self.video_provider = video_provider

    async def swap_pack(
        self,
        *,
        source_pack_id: str,
        target_pack_id: str,
        reference_image: Path,
        mode: str = "character_swap",
        target_object: str = "",
        prompt: str = "",
        resolution: str = "720p",
        concurrency: int = 3,
        on_progress: ProgressCallback | None = None,
    ) -> BuildResult:
        src_dir = self.packs_dir / source_pack_id
        src_manifest_path = src_dir / "manifest.json"
        if not src_manifest_path.is_file():
            raise FileNotFoundError(f"Source pack manifest not found: {src_manifest_path}")

        src_manifest = AnchorGraphManifest.model_validate(
            json.loads(src_manifest_path.read_text(encoding="utf-8"))
        )
        dst_dir = self.packs_dir / target_pack_id
        dst_anchors = dst_dir / "anchors"
        dst_clips = dst_dir / "clips"
        dst_anchors.mkdir(parents=True, exist_ok=True)
        dst_clips.mkdir(parents=True, exist_ok=True)

        vid_p = self.video_provider or build_video_provider(self.cfg)
        sem = asyncio.Semaphore(max(1, concurrency))

        def _src_clip_path(clip_url: str) -> Path:
            rel = clip_url.lstrip("/")
            prefix = f"packs/{source_pack_id}/"
            if rel.startswith(prefix):
                rel = rel[len(prefix) :]
            return src_dir / rel

        swap_jobs: list[tuple[str, str, float, bool]] = []
        for n in src_manifest.idle_nodes:
            swap_jobs.append((n.id, n.clip_url, n.duration_sec, False))
        for d in src_manifest.dock_transitions:
            swap_jobs.append((d.id, d.clip_url, d.duration_sec, False))
        if src_manifest.wait_listen:
            w = src_manifest.wait_listen
            swap_jobs.append((w.id, w.clip_url, w.duration_sec, False))
        for inst in src_manifest.instant_clips:
            swap_jobs.append((inst.id, inst.clip_url, inst.duration_sec, True))

        async def _swap_one(clip_id: str, clip_url: str, dur: float, keep_audio: bool) -> None:
            async with sem:
                await _emit(on_progress, {"stage": "swap_start", "clip_id": clip_id})
                src_mp4 = _src_clip_path(clip_url)
                raw_out = dst_clips / f"_raw_{clip_id}.mp4"
                final_out = dst_clips / f"{clip_id}.mp4"
                await vid_p.swap_video(
                    source_video=src_mp4,
                    reference_image=reference_image,
                    output_path=raw_out,
                    mode="preserve_scene" if mode == "preserve_scene" else "character_swap",
                    target=target_object,
                    prompt=prompt,
                    resolution=resolution,
                    duration_sec=max(5.0, min(12.0, round(dur))),
                    ratio=src_manifest.ratio,
                    generate_audio=keep_audio,
                )
                normalize_clip(raw_out, final_out, keep_audio=keep_audio)
                raw_out.unlink(missing_ok=True)
                await _emit(on_progress, {"stage": "swap_done", "clip_id": clip_id})

        await asyncio.gather(*(_swap_one(cid, curl, dur, ka) for cid, curl, dur, ka in swap_jobs))

        # Re-extract anchors from swapped clips so boundary QA reflects the swapped identity
        new_anchors: dict[str, AnchorSpec] = {}
        for aid, aspec in src_manifest.anchors.items():
            anchor_png = dst_anchors / f"{aid}.png"
            sample_clip = None
            for n in src_manifest.idle_nodes:
                if n.start_anchor == aid:
                    sample_clip = dst_clips / f"{n.id}.mp4"
                    break
            if sample_clip is None and src_manifest.dock_transitions:
                for d in src_manifest.dock_transitions:
                    if d.to_anchor == aid:
                        sample_clip = dst_clips / f"{d.id}.mp4"
                        extract_frame(sample_clip, "last", anchor_png)
                        break
            elif sample_clip is not None:
                extract_frame(sample_clip, 0, anchor_png)
            new_anchors[aid] = AnchorSpec(
                id=aid,
                image_url=f"/packs/{target_pack_id}/anchors/{aid}.png",
                width=aspec.width,
                height=aspec.height,
            )

        def _rewire(url: str) -> str:
            return url.replace(f"/packs/{source_pack_id}/", f"/packs/{target_pack_id}/")

        new_manifest = AnchorGraphManifest(
            pack_id=target_pack_id,
            title=f"{src_manifest.title} · Swapped",
            scenario_id=src_manifest.scenario_id,
            style_id=src_manifest.style_id,
            framing_id=src_manifest.framing_id,
            topology_id=src_manifest.topology_id,
            persona_id=src_manifest.persona_id,
            skin_id=src_manifest.skin_id,
            ratio=src_manifest.ratio,
            width=src_manifest.width,
            height=src_manifest.height,
            is_demo=False,
            anchors=new_anchors,
            idle_nodes=[n.model_copy(update={"clip_url": _rewire(n.clip_url)}) for n in src_manifest.idle_nodes],
            dock_transitions=[d.model_copy(update={"clip_url": _rewire(d.clip_url)}) for d in src_manifest.dock_transitions],
            wait_listen=(
                src_manifest.wait_listen.model_copy(update={"clip_url": _rewire(src_manifest.wait_listen.clip_url)})
                if src_manifest.wait_listen
                else None
            ),
            instant_clips=[i.model_copy(update={"clip_url": _rewire(i.clip_url)}) for i in src_manifest.instant_clips],
        )
        manifest_path = dst_dir / "manifest.json"
        manifest_path.write_text(new_manifest.model_dump_json(indent=2), encoding="utf-8")

        qa_report = audit_pack(dst_dir, mad_threshold=28.0)
        return BuildResult(
            pack_id=target_pack_id,
            pack_dir=str(dst_dir),
            dry_run=False,
            manifest_path=str(manifest_path),
            qa_passed=qa_report.passed,
            max_mad=qa_report.max_observed_mad,
            clips_built=len(swap_jobs),
            blueprint_summary={"source_pack_id": source_pack_id, "mode": mode},
        )
