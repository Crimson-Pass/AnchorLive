"""FFmpeg/FFprobe normalization and boundary pixel MAD seam QA for AnchorLive packs."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops
from pydantic import BaseModel, Field

from anchorlive.config import find_ffmpeg_binary
from anchorlive.templates.schema import AnchorGraphManifest


class ClipQAResult(BaseModel):
    clip_id: str
    path: str
    valid_video: bool
    width: int = 0
    height: int = 0
    duration_sec: float = 0.0
    start_anchor: str
    end_anchor: str
    start_mad: float = 999.0
    end_mad: float = 999.0
    passed: bool = False
    warnings: list[str] = Field(default_factory=list)


class PackQAReport(BaseModel):
    pack_id: str
    passed: bool
    threshold_mad: float
    max_observed_mad: float
    clip_count: int
    clips: list[ClipQAResult]
    errors: list[str] = Field(default_factory=list)


def ffprobe_media(path: Path, *, count_frames: bool = False) -> dict[str, Any]:
    ffprobe = find_ffmpeg_binary("ffprobe")
    cmd = [ffprobe, "-v", "error"]
    if count_frames:
        cmd.append("-count_frames")
        entries = "format=duration,size:stream=codec_type,codec_name,width,height,nb_read_frames,nb_frames,r_frame_rate"
    else:
        entries = "format=duration,size:stream=codec_type,codec_name,width,height,nb_frames,r_frame_rate"
    cmd += ["-show_entries", entries, "-of", "json", str(path)]
    out = subprocess.check_output(cmd, text=True)
    return json.loads(out)


def has_audio_stream(path: Path) -> bool:
    """Return True if an MP4 file contains at least one audio stream."""
    if not path.is_file():
        return False
    try:
        info = ffprobe_media(path)
    except Exception:
        return False
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def extract_frame(mp4_path: Path, frame_index: int | str, out_png: Path) -> Path:
    """Extract exact frame (0 or 'last') from an MP4 file as PNG."""
    ffmpeg = find_ffmpeg_binary("ffmpeg")
    if frame_index == "last":
        info = ffprobe_media(mp4_path, count_frames=True)
        vstreams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
        if not vstreams:
            raise RuntimeError(f"No video stream in {mp4_path}")
        n_frames = int(vstreams[0].get("nb_read_frames") or vstreams[0].get("nb_frames") or 0)
        if n_frames <= 0:
            raise RuntimeError(f"Unable to count frames in {mp4_path}")
        idx = n_frames - 1
    else:
        idx = int(frame_index)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-vf",
            f"select=eq(n\\,{idx})",
            "-vframes",
            "1",
            str(out_png),
        ],
        check=True,
    )
    return out_png


def compute_frame_mad(img_a_path: Path, img_b_path: Path) -> float:
    """Compute Mean Absolute Difference (0..255) across RGB channels between two images."""
    with Image.open(img_a_path) as im_a, Image.open(img_b_path) as im_b:
        rgb_a = im_a.convert("RGB")
        rgb_b = im_b.convert("RGB")
        if rgb_b.size != rgb_a.size:
            rgb_b = rgb_b.resize(rgb_a.size, Image.Resampling.BILINEAR)
        diff = ImageChops.difference(rgb_a, rgb_b)
        hist = diff.histogram()
        total_pixels = rgb_a.size[0] * rgb_a.size[1]
        if total_pixels == 0:
            return 0.0
        # histogram has 256 bins for R, 256 for G, 256 for B
        weighted_sum = 0
        for ch in range(3):
            offset = ch * 256
            for val in range(256):
                weighted_sum += val * hist[offset + val]
        return round(weighted_sum / (total_pixels * 3.0), 4)


def normalize_clip(in_mp4: Path, out_mp4: Path, *, keep_audio: bool = True) -> Path:
    """Re-encode video to browser-friendly keyframe-aligned H.264 MP4 (+faststart)."""
    ffmpeg = find_ffmpeg_binary("ffmpeg")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_mp4.with_suffix(".tmp.mp4")
    cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(in_mp4),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "17",
        "-g",
        "24",
        "-keyint_min",
        "24",
        "-pix_fmt",
        "yuv420p",
    ]
    if keep_audio:
        info = ffprobe_media(in_mp4)
        has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "128k"]
        else:
            cmd += ["-an"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(tmp)]
    subprocess.run(cmd, check=True)
    tmp.replace(out_mp4)
    return out_mp4


def _resolve_pack_asset(pack_dir: Path, url_or_rel: str) -> Path:
    rel = url_or_rel.lstrip("/")
    prefix = f"packs/{pack_dir.name}/"
    if rel.startswith(prefix):
        rel = rel[len(prefix) :]
    return pack_dir / rel


def audit_pack(pack_dir: Path, *, mad_threshold: float = 12.0) -> PackQAReport:
    """Verify manifest integrity, video streams, and start/end frame MAD against anchors."""
    manifest_path = pack_dir / "manifest.json"
    if not manifest_path.is_file():
        return PackQAReport(
            pack_id=pack_dir.name,
            passed=False,
            threshold_mad=mad_threshold,
            max_observed_mad=999.0,
            clip_count=0,
            clips=[],
            errors=[f"Missing manifest.json in {pack_dir}"],
        )

    manifest = AnchorGraphManifest.model_validate(json.loads(manifest_path.read_text(encoding="utf-8")))
    errors: list[str] = []
    anchor_paths: dict[str, Path] = {}
    for aid, aspec in manifest.anchors.items():
        apath = _resolve_pack_asset(pack_dir, aspec.image_url)
        if not apath.is_file():
            errors.append(f"Missing anchor image `{aid}` at {apath}")
        else:
            anchor_paths[aid] = apath

    targets: list[tuple[str, str, str, str]] = []
    for node in manifest.idle_nodes:
        targets.append((node.id, node.clip_url, node.start_anchor, node.end_anchor))
    for dock in manifest.dock_transitions:
        targets.append((dock.id, dock.clip_url, dock.from_anchor, dock.to_anchor))
    if manifest.wait_listen is not None:
        w = manifest.wait_listen
        targets.append((w.id, w.clip_url, w.start_anchor, w.end_anchor))
    for inst in manifest.instant_clips:
        targets.append((inst.id, inst.clip_url, inst.start_anchor, inst.end_anchor))

    results: list[ClipQAResult] = []
    max_mad = 0.0

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for clip_id, clip_url, s_anc, e_anc in targets:
            cpath = _resolve_pack_asset(pack_dir, clip_url)
            if not cpath.is_file():
                results.append(
                    ClipQAResult(
                        clip_id=clip_id,
                        path=str(cpath),
                        valid_video=False,
                        start_anchor=s_anc,
                        end_anchor=e_anc,
                        passed=False,
                        warnings=["Clip file missing"],
                    )
                )
                max_mad = max(max_mad, 999.0)
                continue

            info = ffprobe_media(cpath)
            vstreams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
            if not vstreams:
                results.append(
                    ClipQAResult(
                        clip_id=clip_id,
                        path=str(cpath),
                        valid_video=False,
                        start_anchor=s_anc,
                        end_anchor=e_anc,
                        passed=False,
                        warnings=["No video stream"],
                    )
                )
                max_mad = max(max_mad, 999.0)
                continue

            vw = int(vstreams[0].get("width") or 0)
            vh = int(vstreams[0].get("height") or 0)
            dur = round(float((info.get("format") or {}).get("duration") or 0.0), 3)
            warns: list[str] = []
            s_mad = 999.0
            e_mad = 999.0

            if s_anc in anchor_paths and e_anc in anchor_paths:
                f0 = tmp / f"{clip_id}_f0.png"
                flast = tmp / f"{clip_id}_flast.png"
                extract_frame(cpath, 0, f0)
                extract_frame(cpath, "last", flast)
                s_mad = compute_frame_mad(f0, anchor_paths[s_anc])
                e_mad = compute_frame_mad(flast, anchor_paths[e_anc])
                max_mad = max(max_mad, s_mad, e_mad)
            else:
                warns.append(f"Unknown anchor reference: {s_anc}->{e_anc}")

            clip_ok = s_mad <= mad_threshold and e_mad <= mad_threshold and dur > 0.2
            if not clip_ok:
                warns.append(f"MAD exceeded threshold {mad_threshold} (start={s_mad}, end={e_mad})")

            results.append(
                ClipQAResult(
                    clip_id=clip_id,
                    path=str(cpath),
                    valid_video=True,
                    width=vw,
                    height=vh,
                    duration_sec=dur,
                    start_anchor=s_anc,
                    end_anchor=e_anc,
                    start_mad=s_mad,
                    end_mad=e_mad,
                    passed=clip_ok,
                    warnings=warns,
                )
            )

    all_ok = (not errors) and bool(results) and all(r.passed for r in results)
    manifest.qa_passed = all_ok
    manifest.qa_max_mad = round(max_mad, 4)
    manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    return PackQAReport(
        pack_id=manifest.pack_id,
        passed=all_ok,
        threshold_mad=mad_threshold,
        max_observed_mad=round(max_mad, 4),
        clip_count=len(results),
        clips=results,
        errors=errors,
    )
