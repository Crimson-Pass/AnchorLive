"""Zero-key offline starter pack generator + Gemini Omni 1.2 Flash & Gemini TTS dynamic starter renderer."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import math
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageEnhance

from anchorlive.config import find_ffmpeg_binary, get_repo_root
from anchorlive.templates.schema import (
    AnchorGraphManifest,
    AnchorSpec,
    DockEdgeEntry,
    IdleNodeEntry,
    InstantClipSpec,
    MotionClipEntry,
)
from .qa import audit_pack, extract_frame, ffprobe_media, has_audio_stream, normalize_clip

FPS = 24
DEMO_W = 480
DEMO_H = 854

BeautyTheme = Literal["midnight", "ecommerce", "gamer"]

BEAUTY_PACK_META = {
    "demo-midnight-linxi": {
        "theme": "midnight",
        "title": "林汐 · 深夜暖灯治愈美女 (Starter)",
        "scenario_id": "companion_night",
        "style_id": "cinematic_warm",
        "persona_id": "warm_confidant_zh",
        "skin_id": "douyin_mobile",
    },
    "demo-beauty-joanne": {
        "theme": "ecommerce",
        "title": "乔安 · 清透美妆带货美女 (Starter)",
        "scenario_id": "ecommerce_live",
        "style_id": "commercial_studio",
        "persona_id": "beauty_shop_zh",
        "skin_id": "ecommerce_card",
    },
    "demo-gamer-kiko": {
        "theme": "gamer",
        "title": "星瞳 Kiko · 赛博霓虹电竞美女 (Starter)",
        "scenario_id": "gaming_vtuber",
        "style_id": "cyber_neon_y2k",
        "persona_id": "cyber_gamer_zh",
        "skin_id": "douyin_mobile",
    },
}


def _ease_bell(t: float) -> float:
    """Smooth 0 -> 1 -> 0 bell curve strictly 0.0 at t=0 and t=1."""
    return 0.5 - 0.5 * math.cos(2.0 * math.pi * max(0.0, min(1.0, t)))


def _ease_inout(t: float) -> float:
    """Smooth 0 -> 1 monotonic curve strictly 0.0 at t=0 and 1.0 at t=1."""
    t = max(0.0, min(1.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def _fallback_portrait(theme: BeautyTheme, lean: float = 0.0) -> Image.Image:
    """Graceful fallback studio gradient portrait if starter_anchors are absent."""
    img = Image.new("RGB", (DEMO_W, DEMO_H))
    draw = ImageDraw.Draw(img, "RGBA")
    pal = {
        "midnight": ((24, 24, 42), (54, 36, 48), (255, 198, 128)),
        "ecommerce": ((28, 36, 46), (48, 62, 78), (110, 231, 183)),
        "gamer": ((16, 18, 34), (42, 22, 62), (167, 139, 250)),
    }[theme]
    for y in range(DEMO_H):
        r = y / DEMO_H
        col = tuple(int(pal[0][i] * (1 - r) + pal[1][i] * r) for i in range(3))
        draw.line([(0, y), (DEMO_W, y)], fill=col)
    sc = 1.0 + 0.12 * lean
    cx, cy = DEMO_W // 2, int(DEMO_H * 0.44 + lean * 18)
    draw.ellipse([cx - 64 * sc, cy - 78 * sc, cx + 64 * sc, cy + 78 * sc], fill=(246, 218, 200))
    return img


def _load_starter_anchors(pack_id: str, theme: BeautyTheme) -> tuple[Image.Image, Image.Image]:
    anchor_dir = get_repo_root() / "assets" / "starter_anchors" / pack_id
    hp = anchor_dir / "F_home.png"
    lp = anchor_dir / "F_listen.png"
    if hp.is_file() and lp.is_file():
        with Image.open(hp) as im_h, Image.open(lp) as im_l:
            return im_h.convert("RGB").resize((DEMO_W, DEMO_H), Image.Resampling.LANCZOS), im_l.convert("RGB").resize(
                (DEMO_W, DEMO_H), Image.Resampling.LANCZOS
            )
    return _fallback_portrait(theme, 0.0), _fallback_portrait(theme, 1.0)


def _transform_portrait(
    base: Image.Image,
    *,
    zoom: float = 1.0,
    dx: float = 0.0,
    dy: float = 0.0,
    brightness: float = 1.0,
    overlay_heart: float = 0.0,
    overlay_wave: float = 0.0,
) -> Image.Image:
    """Apply subtle natural camera/breathing motion strictly anchored at zoom=1.0, dx=0, dy=0."""
    if abs(zoom - 1.0) < 1e-4 and abs(dx) < 0.05 and abs(dy) < 0.05 and abs(brightness - 1.0) < 1e-3 and overlay_heart <= 0.01 and overlay_wave <= 0.01:
        return base.copy()

    w, h = base.size
    crop_w = w / zoom
    crop_h = h / zoom
    left = max(0.0, min(w - crop_w, (w - crop_w) * 0.5 + dx))
    top = max(0.0, min(h - crop_h, (h - crop_h) * 0.5 + dy))
    frame = base.crop((left, top, left + crop_w, top + crop_h)).resize((w, h), Image.Resampling.BICUBIC)
    if abs(brightness - 1.0) >= 1e-3:
        frame = ImageEnhance.Brightness(frame).enhance(brightness)

    if overlay_heart > 0.02 or overlay_wave > 0.02:
        rgba = frame.convert("RGBA")
        draw = ImageDraw.Draw(rgba, "RGBA")
        if overlay_heart > 0.02:
            alpha = int(190 * math.sin(min(1.0, overlay_heart) * math.pi))
            hx = int(w * 0.72)
            hy = int(h * (0.46 - 0.14 * overlay_heart))
            r = int(16 + 8 * overlay_heart)
            draw.ellipse([hx - r, hy - r, hx + r, hy + r], fill=(251, 113, 133, alpha))
            draw.ellipse([hx - r * 2 + 8, hy - r, hx + 8, hy + r], fill=(251, 113, 133, alpha))
        if overlay_wave > 0.02:
            alpha = int(140 * math.sin(min(1.0, overlay_wave) * math.pi))
            draw.ellipse([w - 92, 92, w - 34, 150], fill=(110, 231, 183, alpha // 2), outline=(110, 231, 183, alpha), width=3)
        frame = rgba.convert("RGB")
    return frame


def _write_tone_wav(wav_path: Path, duration_sec: float, freq: float = 523.25) -> None:
    sr = 24000
    n_samples = int(sr * duration_sec)
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            t = i / sr
            env = math.exp(-t * 5.0) * 0.14 if t < 0.65 else 0.0015
            s = env * math.sin(2.0 * math.pi * freq * t) + 0.001 * math.sin(2.0 * math.pi * 110.0 * t)
            val = max(-32767, min(32767, int(s * 32767)))
            frames.extend(val.to_bytes(2, "little", signed=True))
        wf.writeframes(bytes(frames))


def _encode_frames_to_mp4(frames_dir: Path, out_mp4: Path, wav_path: Path | None = None) -> None:
    ffmpeg = find_ffmpeg_binary("ffmpeg")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-framerate",
        str(FPS),
        "-i",
        str(frames_dir / "f_%04d.png"),
    ]
    if wav_path is not None:
        cmd += ["-i", str(wav_path)]
    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-g",
        "24",
        "-keyint_min",
        "24",
        "-pix_fmt",
        "yuv420p",
    ]
    if wav_path is not None:
        cmd += ["-c:a", "aac", "-b:a", "96k", "-shortest"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(out_mp4)]
    subprocess.run(cmd, check=True)


def _render_clip(
    out_mp4: Path,
    duration_sec: float,
    frame_fn,
    *,
    with_audio: bool = False,
    chime_freq: float = 523.25,
) -> float:
    n_frames = max(24, int(round(duration_sec * FPS)))
    ffmpeg = find_ffmpeg_binary("ffmpeg")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        wav_path: Path | None = None
        if with_audio:
            wav_path = tmp / "audio.wav"
            _write_tone_wav(wav_path, n_frames / FPS, freq=chime_freq)

        cmd = [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{DEMO_W}x{DEMO_H}",
            "-r",
            str(FPS),
            "-i",
            "-",
        ]
        if wav_path is not None:
            cmd += ["-i", str(wav_path)]
        cmd += [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "18",
            "-g",
            "24",
            "-keyint_min",
            "24",
            "-pix_fmt",
            "yuv420p",
        ]
        if wav_path is not None:
            cmd += ["-c:a", "aac", "-b:a", "96k", "-shortest"]
        else:
            cmd += ["-an"]
        cmd += ["-movflags", "+faststart", str(out_mp4)]

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        try:
            for i in range(n_frames):
                t = i / (n_frames - 1)
                im = frame_fn(t)
                if im.size != (DEMO_W, DEMO_H):
                    im = im.resize((DEMO_W, DEMO_H), Image.Resampling.BICUBIC)
                if im.mode != "RGB":
                    im = im.convert("RGB")
                proc.stdin.write(im.tobytes())
        finally:
            proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"ffmpeg rawvideo encode failed with code {ret} for {out_mp4}")
    return round(n_frames / FPS, 3)


def generate_demo_pack(
    pack_id: str,
    theme: BeautyTheme = "midnight",
    packs_dir: Path | None = None,
) -> Path:
    """Generate a pixel-locked photorealistic beauty starter pack and run MAD QA."""
    meta = BEAUTY_PACK_META.get(
        pack_id,
        {
            "theme": theme,
            "title": f"{pack_id} (Starter)",
            "scenario_id": "ecommerce_live" if theme == "ecommerce" else ("gaming_vtuber" if theme == "gamer" else "companion_night"),
            "style_id": "commercial_studio" if theme == "ecommerce" else ("cyber_neon_y2k" if theme == "gamer" else "cinematic_warm"),
            "persona_id": "beauty_shop_zh" if theme == "ecommerce" else ("cyber_gamer_zh" if theme == "gamer" else "warm_confidant_zh"),
            "skin_id": "ecommerce_card" if theme == "ecommerce" else "douyin_mobile",
        },
    )
    use_theme: BeautyTheme = meta["theme"]
    base = packs_dir or (get_repo_root() / "packs")
    pack_dir = base / pack_id
    anchors_dir = pack_dir / "anchors"
    clips_dir = pack_dir / "clips"
    anchors_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)

    f_home_img, f_listen_img = _load_starter_anchors(pack_id, use_theme)
    f_home_png = anchors_dir / "F_home.png"
    f_listen_png = anchors_dir / "F_listen.png"
    f_home_img.save(f_home_png)
    f_listen_img.save(f_listen_png)

    # 6 tiered idle clips covering calm (65%), medium (25%), thinking, and rare (10%)
    idle_specs = [
        (
            "calm_steady_breath",
            "平稳呼吸静坐 (Calm)",
            "idle",
            "calm",
            65.0,
            0.0,
            lambda t: _transform_portrait(
                f_home_img,
                zoom=1.0 + 0.012 * _ease_bell(t),
                dy=-2.0 * _ease_bell(t),
            ),
        ),
        (
            "calm_slow_blink",
            "柔光微倾凝视 (Calm)",
            "idle",
            "calm",
            65.0,
            0.0,
            lambda t: _transform_portrait(
                f_home_img,
                zoom=1.0 + 0.008 * _ease_bell(t),
                dx=2.5 * math.sin(2.0 * math.pi * t) * _ease_bell(t),
                brightness=1.0 + 0.015 * _ease_bell(t),
            ),
        ),
        (
            "idle_hair_tuck" if use_theme == "midnight" else ("idle_product_turn" if use_theme == "ecommerce" else "idle_headset_vibe"),
            "轻偏头柔和律动 (Medium)",
            "idle",
            "medium",
            25.0,
            12.0,
            lambda t: _transform_portrait(
                f_home_img,
                zoom=1.0 + 0.024 * _ease_bell(t),
                dx=6.0 * math.sin(2.0 * math.pi * t) * _ease_bell(t),
                dy=-3.0 * _ease_bell(t),
            ),
        ),
        (
            "idle_chin_rest" if use_theme == "midnight" else ("idle_desk_organize" if use_theme == "ecommerce" else "idle_controller_sway"),
            "松弛切换重心 (Medium)",
            "idle",
            "medium",
            25.0,
            12.0,
            lambda t: _transform_portrait(
                f_home_img,
                zoom=1.0 + 0.018 * _ease_bell(t),
                dx=-6.0 * _ease_bell(t),
                dy=3.0 * _ease_bell(t),
            ),
        ),
        (
            "idle_read_chat_nod",
            "看公屏思考轻点头 (Thinking)",
            "thinking",
            "calm",
            30.0,
            8.0,
            lambda t: _transform_portrait(
                f_home_img,
                zoom=1.0 + 0.02 * _ease_bell(t),
                dy=5.0 * math.sin(2.0 * math.pi * t) * _ease_bell(t),
            ),
        ),
        (
            "idle_stretch_smile",
            "舒展微拉近彩蛋 (Rare)",
            "idle",
            "rare",
            10.0,
            25.0,
            lambda t: _transform_portrait(
                f_home_img,
                zoom=1.0 + 0.036 * _ease_bell(t),
                dy=-5.0 * _ease_bell(t),
                brightness=1.0 + 0.03 * _ease_bell(t),
            ),
        ),
    ]

    idle_nodes: list[IdleNodeEntry] = []
    # Precompute CTA / instant definitions before parallel rendering
    cta_spec = {
        "midnight": (
            "instant_goodnight",
            "chat",
            "goodnight",
            "(晚安|睡觉|下播|明天见|拜拜)",
            "晚安啦宝子，早点盖好被子休息，明天还在这里等你喔～",
        ),
        "ecommerce": (
            "instant_cta",
            "cta",
            "price_cta",
            "(多少钱|价格|怎么买|链接|几号|优惠|有券)",
            "价格已经锁在左下角一号链接啦，拍一发三限时福利喔！",
        ),
        "gamer": (
            "instant_hype_gg",
            "chat",
            "hype_gg",
            "(666|牛逼|nb|帅|gg|漂亮|绝了)",
            "漂亮！！这波极限操作帅不帅？公屏 666 刷起来！",
        ),
    }[use_theme]

    hello_line = {
        "midnight": "哈喽宝子来啦～快坐下来陪我聊会儿天嘛！",
        "ecommerce": "欢迎新进直播间的宝子，今天一号链接精华买一送多超划算！",
        "gamer": "哟欢迎大佬进房！今天准备双排上分还是看我带飞呀？",
    }[use_theme]

    gift_line = {
        "midnight": "哇谢谢宝子送的小礼物呀，比个小心心给你！",
        "ecommerce": "谢谢宝子点赞送礼！加购的姐妹优先安排顺丰发货喔！",
        "gamer": "感谢老板投喂！这波必须给你秀个极限操作，冲冲冲！",
    }[use_theme]

    instant_defs = [
        (
            "instant_hello",
            "chat",
            "hello",
            "^(?:hi|hello|hey)(?:[!！?？~～.\\s]*$)|^(?:哈喽|你好|您好|晚上好|在吗|嗨)|(刚来|进房|报道)",
            hello_line,
            lambda t: _transform_portrait(f_home_img, zoom=1.0 + 0.028 * _ease_bell(t), overlay_wave=t if 0.05 < t < 0.95 else 0.0),
            587.33,
        ),
        (
            "instant_gift",
            "gift",
            "gift",
            "(礼物|送你|小心心|玫瑰|火箭|嘉年华|比心|打赏)",
            gift_line,
            lambda t: _transform_portrait(f_home_img, zoom=1.0 + 0.03 * _ease_bell(t), overlay_heart=t if 0.05 < t < 0.95 else 0.0),
            659.25,
        ),
        (
            cta_spec[0],
            cta_spec[1],
            cta_spec[2],
            cta_spec[3],
            cta_spec[4],
            lambda t: _transform_portrait(
                f_home_img,
                zoom=1.0 + 0.025 * _ease_bell(t),
                brightness=1.0 + 0.035 * _ease_bell(t),
            ),
            523.25,
        ),
    ]

    reply_lines = {
        "midnight": [
            "哈哈看到你的弹幕啦，今晚不管多忙都记得先歇一口气喔～",
            "这个梗我接住啦！能在这里陪你聊会儿天超开心的。",
        ],
        "ecommerce": [
            "宝子问得太准啦！这款精华上脸特别清爽不黏腻，敏敏肌放心冲。",
            "一号链接现在拍立减还送旅行装，库存不多先领券锁单喔！",
        ],
        "gamer": [
            "收到弹幕啦兄弟！下把开黑缺个给力队友就等你上车～",
            "放心吧这局手感火热，看我待会直接把对面拿捏住！",
        ],
    }[use_theme]

    dock_mp4 = clips_dir / "dock_to_listen.mp4"
    wait_mp4 = clips_dir / "wait_listen.mp4"

    with ThreadPoolExecutor(max_workers=4) as pool:
        idle_futs = {
            cid: pool.submit(_render_clip, clips_dir / f"{cid}.mp4", 2.2, fn, with_audio=False)
            for cid, _label, _role, _tier, _weight, _cooldown, fn in idle_specs
        }
        dock_fut = pool.submit(
            _render_clip,
            dock_mp4,
            1.8,
            lambda t: Image.blend(
                _transform_portrait(f_home_img, zoom=1.0 + 0.04 * _ease_inout(t)),
                _transform_portrait(f_listen_img, zoom=1.0 + 0.02 * (1.0 - _ease_inout(t))),
                _ease_inout(t),
            ),
            with_audio=False,
        )
        wait_fut = pool.submit(
            _render_clip,
            wait_mp4,
            2.2,
            lambda t: _transform_portrait(
                f_listen_img,
                zoom=1.0 + 0.015 * _ease_bell(t),
                dy=4.0 * math.sin(2.0 * math.pi * t) * _ease_bell(t),
            ),
            with_audio=False,
        )
        instant_futs = {
            cid: pool.submit(_render_clip, clips_dir / f"{cid}.mp4", 2.4, fn, with_audio=True, chime_freq=freq)
            for cid, _ev, _intent, _pat, _txt, fn, freq in instant_defs
        }
        reply_futs = [
            pool.submit(
                _render_clip,
                clips_dir / f"demo_live_reply_{idx}.mp4",
                2.6,
                lambda t: Image.blend(
                    _transform_portrait(f_listen_img, zoom=1.0 + 0.015 * _ease_bell(t)),
                    _transform_portrait(f_home_img, zoom=1.0 + 0.02 * (1.0 - _ease_inout(t))),
                    _ease_inout(t),
                ),
                with_audio=True,
                chime_freq=440.0 + idx * 60.0,
            )
            for idx, _reply_txt in enumerate(reply_lines, 1)
        ]

        for cid, label, role, tier, weight, cooldown, _fn in idle_specs:
            dur = idle_futs[cid].result()
            if cid == idle_specs[0][0]:
                extract_frame(clips_dir / f"{cid}.mp4", 0, f_home_png)
            idle_nodes.append(
                IdleNodeEntry(
                    id=cid,
                    label=label,
                    role=role,
                    tier=tier,
                    weight=weight,
                    cooldown_sec=cooldown,
                    clip_url=f"/packs/{pack_id}/clips/{cid}.mp4",
                    start_anchor="F_home",
                    end_anchor="F_home",
                    duration_sec=dur,
                )
            )

        dock_dur = dock_fut.result()
        extract_frame(dock_mp4, "last", f_listen_png)
        wait_dur = wait_fut.result()

        instant_clips: list[InstantClipSpec] = []
        for cid, ev, intent, pat, txt, _fn, _freq in instant_defs:
            dur = instant_futs[cid].result()
            instant_clips.append(
                InstantClipSpec(
                    id=cid,
                    event=ev,
                    intent=intent,
                    pattern=pat,
                    text=txt,
                    clip_url=f"/packs/{pack_id}/clips/{cid}.mp4",
                    start_anchor="F_home",
                    end_anchor="F_home",
                    duration_sec=dur,
                )
            )

        demo_replies: list[dict[str, str]] = []
        for idx, (reply_txt, fut) in enumerate(zip(reply_lines, reply_futs), 1):
            dur = fut.result()
            demo_replies.append(
                {
                    "id": f"demo_live_reply_{idx}",
                    "clip_url": f"/packs/{pack_id}/clips/demo_live_reply_{idx}.mp4",
                    "text": reply_txt,
                    "duration_sec": str(dur),
                }
            )

    manifest = AnchorGraphManifest(
        pack_id=pack_id,
        title=meta["title"],
        scenario_id=meta["scenario_id"],
        style_id=meta["style_id"],
        framing_id="vertical_9_16",
        topology_id="standard_dual",
        persona_id=meta["persona_id"],
        skin_id=meta["skin_id"],
        ratio="9:16",
        width=DEMO_W,
        height=DEMO_H,
        is_demo=True,
        render_engine="offline_preview",
        anchors={
            "F_home": AnchorSpec(id="F_home", image_url=f"/packs/{pack_id}/anchors/F_home.png", width=DEMO_W, height=DEMO_H),
            "F_listen": AnchorSpec(id="F_listen", image_url=f"/packs/{pack_id}/anchors/F_listen.png", width=DEMO_W, height=DEMO_H),
        },
        idle_nodes=idle_nodes,
        dock_transitions=[
            DockEdgeEntry(
                id="dock_to_listen",
                from_anchor="F_home",
                to_anchor="F_listen",
                clip_url=f"/packs/{pack_id}/clips/dock_to_listen.mp4",
                duration_sec=dock_dur,
            )
        ],
        wait_listen=MotionClipEntry(
            id="wait_listen",
            kind="wait",
            clip_url=f"/packs/{pack_id}/clips/wait_listen.mp4",
            start_anchor="F_listen",
            end_anchor="F_listen",
            duration_sec=wait_dur,
            muted=True,
        ),
        instant_clips=instant_clips,
        demo_live_replies=demo_replies,
    )
    (pack_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    audit_pack(pack_dir, mad_threshold=3.0)
    return pack_dir


def _scale_to_demo_mp4(in_mp4: Path, out_mp4: Path, *, keep_audio: bool = False) -> None:
    ffmpeg = find_ffmpeg_binary("ffmpeg")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_mp4.with_suffix(".norm.mp4")
    cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(in_mp4),
        "-vf",
        f"scale={DEMO_W}:{DEMO_H}:force_original_aspect_ratio=increase,crop={DEMO_W}:{DEMO_H},fps={FPS}",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-g",
        "24",
        "-keyint_min",
        "24",
        "-pix_fmt",
        "yuv420p",
    ]
    if keep_audio and has_audio_stream(in_mp4):
        info = ffprobe_media(in_mp4)
        vdur = 0.0
        for st in info.get("streams", []):
            if st.get("codec_type") == "video":
                vdur = float(st.get("duration") or 0.0)
                break
        if vdur <= 0.0:
            vdur = float((info.get("format") or {}).get("duration") or 0.0)
        af = "loudnorm=I=-16:TP=-1.5:LRA=11"
        if vdur > 0.2:
            af += f",apad,atrim=0:{vdur:.4f}"
        cmd += ["-c:a", "aac", "-b:a", "128k", "-af", af, "-shortest"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(tmp)]
    subprocess.run(cmd, check=True)
    tmp.replace(out_mp4)


async def render_gemini_demo_pack(
    pack_id: str,
    *,
    api_key: str = "",
    packs_dir: Path | None = None,
    video_model: str = "gemini-omni-1.2-flash",
    tts_model: str = "gemini-3.8-flash-tts",
    resolution: str = "720p",
    concurrency: int = 2,
    save_to_starter_assets: bool = True,
    force: bool = False,
    vertex_project: str = "",
    vertex_location: str = "us-central1",
) -> Path:
    """Upgrade a starter beauty pack to real AI video (Gemini / Vertex AI) with native lip-synced audio."""
    from anchorlive.factory.builder import PackBuilder
    from anchorlive.providers.base import ProviderError
    from anchorlive.providers.gemini_provider import GeminiTTSProvider, GeminiVideoProvider, VertexAIVideoProvider
    from anchorlive.providers.tts import EdgeTTSProvider
    import json
    import shutil

    meta = BEAUTY_PACK_META[pack_id]
    use_theme: BeautyTheme = meta["theme"]
    base = packs_dir or (get_repo_root() / "packs")
    pack_dir = base / pack_id
    anchors_dir = pack_dir / "anchors"
    clips_dir = pack_dir / "clips"
    audio_dir = pack_dir / "audio"
    anchors_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)

    cache_version = "v2_native_audio"
    cache_path = pack_dir / ".gemini_cache.json"
    if not force and cache_path.is_file():
        loaded_cache = json.loads(cache_path.read_text(encoding="utf-8"))
        gcache = loaded_cache if loaded_cache.get("version") == cache_version else {"version": cache_version, "clips": {}}
    else:
        gcache = {"version": cache_version, "clips": {}}

    f_home_img, f_listen_img = _load_starter_anchors(pack_id, use_theme)
    f_home_png = anchors_dir / "F_home.png"
    f_listen_png = anchors_dir / "F_listen.png"
    f_home_img.save(f_home_png)
    f_listen_img.save(f_listen_png)

    if vertex_project:
        fallback_model = (
            "veo-3.1-lite-generate-001" if video_model == "veo-3.1-fast-generate-001" else "veo-3.1-fast-generate-001"
        )
        ordered_models = list(dict.fromkeys([video_model, fallback_model]))
        vid_providers = [
            VertexAIVideoProvider(project_id=vertex_project, location=vertex_location, model=m)
            for m in ordered_models
        ]
    else:
        ordered_models = list(dict.fromkeys([video_model, "gemini-omni-1.1-flash"]))
        vid_providers = [GeminiVideoProvider(api_key=api_key, model=m) for m in ordered_models]
    exhausted_models: set[str] = set()
    tts_p = GeminiTTSProvider(api_key=api_key, model=tts_model) if api_key else EdgeTTSProvider()
    voice_map = {
        "demo-midnight-linxi": "Aoede",
        "demo-beauty-joanne": "Kore",
        "demo-gamer-kiko": "Leda",
    }
    voice_style_map = {
        "demo-midnight-linxi": "gentle, warm, soothing young Chinese woman's natural Mandarin voice",
        "demo-beauty-joanne": "sweet, bright, lively young Chinese beauty streamer's Mandarin voice",
        "demo-gamer-kiko": "crisp, confident, playful young Chinese gamer girl's Mandarin voice",
    }
    voice = voice_map.get(pack_id, "Aoede")
    voice_style = voice_style_map.get(pack_id, "natural friendly Mandarin female voice")
    sem = asyncio.Semaphore(max(1, concurrency))

    # 10 varied idle motions (staggered 4s/5s/6s durations + F_listen dwell loop) so idles feel natural, never repetitive
    theme_idle_prompts = {
        "midnight": [
            ("calm_steady_breath", "平稳呼吸微笑 (Calm)", "idle", "calm", 55.0, 8.0, 5.0, "F_home", "F_home", "Warm cozy bedroom livestream host breathing calmly with natural micro eye contact and relaxed smile, locked tripod camera, single unbroken shot, no speech or talking."),
            ("calm_slow_blink", "柔光轻眨歪头 (Calm)", "idle", "calm", 55.0, 8.0, 4.0, "F_home", "F_home", "Warm cozy livestream host blinking slowly, gently tilting her head slightly with an affectionate smile, returning cleanly to ending pose, locked camera, single unbroken shot, no speech."),
            ("calm_glance_chat", "扫视公屏微抿唇 (Calm)", "idle", "calm", 48.0, 10.0, 5.0, "F_home", "F_home", "Cozy midnight host softly glances down slightly as if reading live chat comments, gives a tiny amused smile and looks back into the lens cleanly, locked tripod camera, no talking."),
            ("calm_relaxed_sway", "微晃肩颈舒缓 (Calm)", "idle", "calm", 48.0, 10.0, 6.0, "F_home", "F_home", "Late-night host settles comfortably in her seat with a soft shoulder shift and peaceful warm gaze, returning smoothly to the exact ending posture, locked camera, no talking."),
            ("idle_hair_tuck", "轻拨鬓发柔和律动 (Medium)", "idle", "medium", 25.0, 16.0, 5.0, "F_home", "F_home", "Host gently raises her hand to tuck a strand of hair behind her ear with a warm natural smile, then smoothly lowers her hand to the exact ending pose, locked camera, no talking."),
            ("idle_chin_rest", "托腮沉思浅笑 (Medium)", "idle", "medium", 22.0, 18.0, 5.0, "F_home", "F_home", "Host rests her chin lightly against her fingertips thoughtfully for a moment, then smoothly settles back to the exact ending pose, locked camera, no talking."),
            ("idle_mic_adjust", "轻触调麦小动作 (Medium)", "idle", "medium", 22.0, 18.0, 4.0, "F_home", "F_home", "Host lightly taps the desktop condenser mic stand softly as if checking sound, returning cleanly to the exact resting pose, locked camera, no speech."),
            ("idle_read_chat_nod", "看公屏思考轻点头 (Thinking)", "thinking", "medium", 28.0, 12.0, 4.0, "F_home", "F_home", "Host gazes toward the screen reading viewer chat attentively and gives a gentle understanding nod, returning smoothly to exact ending pose, locked camera, no talking."),
            ("idle_stretch_smile", "舒展微笑彩蛋 (Rare)", "idle", "rare", 10.0, 32.0, 6.0, "F_home", "F_home", "Host relaxes shoulders slightly with a soft blissful sigh and radiant warm smile before returning cleanly to the ending posture, locked camera, no speech."),
            ("idle_listen_calm", "凑近托腮静候 (Listen)", "idle", "calm", 50.0, 6.0, 5.0, "F_listen", "F_listen", "Holding her close attentive pose with her hand softly near her cheek, she blinks naturally and listens warmly to viewers, returning smoothly to the exact ending frame, locked camera, no talking."),
        ],
        "ecommerce": [
            ("calm_steady_breath", "平稳呼吸静坐 (Calm)", "idle", "calm", 55.0, 8.0, 5.0, "F_home", "F_home", "Bright beauty studio host breathing naturally with a poised welcoming smile, locked tripod camera, single unbroken shot, no speech."),
            ("calm_slow_blink", "清透微笑眨眼 (Calm)", "idle", "calm", 55.0, 8.0, 4.0, "F_home", "F_home", "Beauty host blinks naturally and shifts gaze subtly with radiant studio lighting, returning to exact ending pose, locked camera, no talking."),
            ("calm_scan_chat", "看弹幕温柔浅笑 (Calm)", "idle", "calm", 48.0, 10.0, 5.0, "F_home", "F_home", "Beauty host softly glances down toward mobile chat comments with a gentle pleased nod and returns to lens contact, locked camera, no speech."),
            ("calm_cardigan_poise", "仪态端庄甜笑 (Calm)", "idle", "calm", 48.0, 10.0, 6.0, "F_home", "F_home", "Beauty host adjusts posture gracefully with serene blinking and warm studio glow, returning cleanly to the exact ending posture, locked camera, no speech."),
            ("idle_product_turn", "轻抬手整理展示 (Medium)", "idle", "medium", 25.0, 16.0, 5.0, "F_home", "F_home", "Beauty host subtly raises one hand near her collarbone in an elegant gesture, then rests her hand back down to the exact ending pose, locked camera, no speech."),
            ("idle_desk_organize", "整理桌面微调仪态 (Medium)", "idle", "medium", 22.0, 18.0, 5.0, "F_home", "F_home", "Beauty host gently smooths a wispy temple hair strand and adjusts posture gracefully, returning smoothly to the exact ending pose, locked camera, no talking."),
            ("idle_count_fingers", "温柔比划卖点手势 (Medium)", "idle", "medium", 22.0, 18.0, 4.0, "F_home", "F_home", "Beauty host shows a poised tiny finger poise gracefully before relaxing smoothly back to the exact ending pose, locked camera, no speech."),
            ("idle_read_chat_nod", "看公屏思考轻点头 (Thinking)", "thinking", "medium", 28.0, 12.0, 4.0, "F_home", "F_home", "Beauty host reads viewer comments attentively and nods gently with an encouraging smile, returning cleanly to the ending pose, locked camera, no talking."),
            ("idle_stretch_smile", "元气元光甜笑彩蛋 (Rare)", "idle", "rare", 10.0, 32.0, 6.0, "F_home", "F_home", "Beauty host beams warmly toward the camera with a bright delighted smile and head tilt, returning smoothly to the ending posture, locked camera, no speech."),
            ("idle_listen_calm", "举精华瓶静候互动 (Listen)", "idle", "calm", 50.0, 6.0, 5.0, "F_listen", "F_listen", "Holding the frosted serum dropper bottle gracefully beside her cheek, she tilts the bottle very slightly under studio light with a warm attentive smile, returning smoothly to exact ending pose, locked camera, no talking."),
        ],
        "gamer": [
            ("calm_steady_breath", "平稳呼吸待机 (Calm)", "idle", "calm", 55.0, 8.0, 5.0, "F_home", "F_home", "Cyberpunk neon esports streamer sitting relaxed in gaming chair, subtle breathing and confident smirk, locked tripod camera, single unbroken shot, no speech."),
            ("calm_slow_blink", "霓虹眨眼微晃 (Calm)", "idle", "calm", 55.0, 8.0, 4.0, "F_home", "F_home", "Esports streamer blinks naturally and tilts chin subtly under neon pink-cyan lights, returning to exact ending pose, locked camera, no talking."),
            ("calm_screen_peek", "瞄屏幕盯战绩 (Calm)", "idle", "calm", 48.0, 10.0, 5.0, "F_home", "F_home", "Esports streamer briefly glances aside toward her offscreen monitor then looks back into camera with a sharp knowing grin, locked camera, no talking."),
            ("calm_beat_groove", "随节拍轻点下巴 (Calm)", "idle", "calm", 48.0, 10.0, 6.0, "F_home", "F_home", "Esports streamer bobs her head very subtly to a chill lo-fi beat with playful eyes, returning cleanly to exact ending pose, locked camera, no speech."),
            ("idle_headset_vibe", "轻碰脖间耳机 (Medium)", "idle", "medium", 25.0, 16.0, 5.0, "F_home", "F_home", "Esports streamer lightly touches the white gaming headset resting around her neck while smirking playfully, returning smoothly to exact ending pose, locked camera, no speech."),
            ("idle_hair_flip", "轻拨银紫挑染短发 (Medium)", "idle", "medium", 22.0, 18.0, 5.0, "F_home", "F_home", "Esports streamer casually flicks back her ash-platinum face-framing hair strand, returning smoothly to the exact ending posture, locked camera, no speech."),
            ("idle_controller_sway", "松弛切换重心 (Medium)", "idle", "medium", 22.0, 18.0, 4.0, "F_home", "F_home", "Esports streamer shifts shoulders playfully in her gaming chair with cool swagger, returning cleanly to exact ending pose, locked camera, no speech."),
            ("idle_read_chat_nod", "看公屏挑眉点头 (Thinking)", "thinking", "medium", 28.0, 12.0, 4.0, "F_home", "F_home", "Esports streamer reads chat attentively with a raised eyebrow and sharp nod, returning smoothly to the exact ending pose, locked camera, no talking."),
            ("idle_stretch_smile", "歪头挑眉彩蛋 (Rare)", "idle", "rare", 10.0, 32.0, 6.0, "F_home", "F_home", "Esports streamer flashes a mischievous playful smirk with a quick eyebrow lift and confident chill poise, returning to exact ending pose, locked camera, no talking."),
            ("idle_listen_calm", "托颌挑眉读弹幕 (Listen)", "idle", "calm", 50.0, 6.0, 5.0, "F_listen", "F_listen", "Holding her close-up teasing pose with fingers lightly resting near her jawline, she blinks calmly reading barrage chat with a sly smile, returning smoothly to exact ending pose, locked camera, no talking."),
        ],
    }[use_theme]

    async def _gen_vid(
        cid: str,
        first_p: Path,
        last_p: Path,
        prompt: str,
        dur_sec: float,
        *,
        keep_audio: bool = False,
        mark_cached: bool = True,
    ) -> float:
        out_mp4 = clips_dir / f"{cid}.mp4"
        if out_mp4.is_file() and cid in gcache.get("clips", {}):
            print(f"  [Cache Hit] {pack_id}/{cid}", flush=True)
            return float(gcache["clips"][cid])
        # Reuse existing real Gemini silent clip from prebuilt assets if present and not forced
        prebuilt_clip = get_repo_root() / "assets" / "starter_packs" / pack_id / "clips" / f"{cid}.mp4"
        if not force and not keep_audio and prebuilt_clip.is_file():
            shutil.copy2(prebuilt_clip, out_mp4)
            info = ffprobe_media(out_mp4)
            dur = round(float((info.get("format") or {}).get("duration") or dur_sec), 3)
            if mark_cached:
                gcache.setdefault("clips", {})[cid] = dur
                gcache["version"] = cache_version
                cache_path.write_text(json.dumps(gcache, indent=2), encoding="utf-8")
            print(f"  [Reuse Silent Clip] {pack_id}/{cid} ({dur}s)", flush=True)
            return dur
        raw_mp4 = clips_dir / f"_raw_{cid}.mp4"
        async with sem:
            print(f"  [AI Video] {pack_id}/{cid} ({dur_sec}s, {resolution}, audio={keep_audio})...", flush=True)
            last_exc: Exception | None = None
            active_providers = [p for p in vid_providers if p.model not in exhausted_models] or vid_providers
            for idx_p, prov in enumerate(active_providers):
                try:
                    await prov.generate_video(
                        prompt=prompt,
                        first_frame=first_p,
                        last_frame=last_p,
                        output_path=raw_mp4,
                        duration_sec=dur_sec,
                        resolution=resolution,
                        ratio="9:16",
                        generate_audio=keep_audio,
                    )
                    last_exc = None
                    break
                except ProviderError as exc:
                    last_exc = exc
                    msg_l = str(exc).lower()
                    if "429" in msg_l or "too_many_requests" in msg_l or "resource_exhausted" in msg_l:
                        exhausted_models.add(prov.model)
                    if idx_p + 1 < len(active_providers):
                        next_m = active_providers[idx_p + 1].model
                        print(f"  [Fallback -> {next_m}] {pack_id}/{cid} ({exc})", flush=True)
            if last_exc is not None:
                raise last_exc
            _scale_to_demo_mp4(raw_mp4, out_mp4, keep_audio=keep_audio)
            raw_mp4.unlink(missing_ok=True)
        info = ffprobe_media(out_mp4)
        dur = round(float((info.get("format") or {}).get("duration") or dur_sec), 3)
        if mark_cached:
            gcache.setdefault("clips", {})[cid] = dur
            gcache["version"] = cache_version
            cache_path.write_text(json.dumps(gcache, indent=2), encoding="utf-8")
        return dur

    async def _gen_speaking_clip(cid: str, first_p: Path, last_p: Path, action_desc: str, speech_text: str, dur_sec: float) -> float:
        out_mp4 = clips_dir / f"{cid}.mp4"
        if out_mp4.is_file() and cid in gcache.get("clips", {}):
            print(f"  [Cache Hit] {pack_id}/{cid}", flush=True)
            return float(gcache["clips"][cid])
        sync_prompt = (
            "Single unbroken static tripod livestream shot with no scene cuts, no camera zoom, no pan. "
            "Strictly NO on-screen text, NO Chinese characters, NO subtitles, NO captions, NO watermarks anywhere in the frame. "
            f"{action_desc}. Keep framing and lighting identical, returning smoothly to the exact ending pose. "
            f"Audio: clean close-mic {voice_style} speaking ONLY this exact Mandarin line with perfectly synced natural lip movements "
            f"(completed within {int(dur_sec)} seconds): \"{speech_text}\" "
            "Strictly NO background music, NO piano, NO sound effects."
        )
        dur = await _gen_vid(cid, first_p, last_p, sync_prompt, dur_sec, keep_audio=True, mark_cached=False)
        if not has_audio_stream(out_mp4):
            # Only fallback to Gemini TTS if the upstream video omitted an audio stream
            wav_path = audio_dir / f"{cid}.wav"
            print(f"  [TTS Fallback] {pack_id}/{cid} ({voice})...", flush=True)
            await tts_p.synthesize(text=speech_text, output_path=wav_path, voice=voice)
            PackBuilder._mux_audio(out_mp4, wav_path)
        gcache.setdefault("clips", {})[cid] = dur
        gcache["version"] = cache_version
        cache_path.write_text(json.dumps(gcache, indent=2), encoding="utf-8")
        return dur

    anchor_path_map = {"F_home": f_home_png, "F_listen": f_listen_png}

    instant_specs_full = {
        "midnight": [
            ("instant_hello_1", "chat", "hello", "^(?:hi|hello|hey)(?:[!！?？~～.\\s]*$)|^(?:哈喽|你好|您好|晚上好|在吗|嗨)|(刚来|进房|报道)", "哈喽宝子来啦，快坐下来陪我聊会儿天吧。", "Host waves softly with a warm welcoming smile"),
            ("instant_hello_2", "chat", "hello", "^(?:hi|hello|hey)(?:[!！?？~～.\\s]*$)|^(?:哈喽|你好|您好|晚上好|在吗|嗨)|(刚来|进房|报道)", "晚上好呀，刚忙完的话来这里歇口气。", "Host tilts head affectionately greeting a new viewer"),
            ("instant_gift_1", "gift", "gift", "(礼物|送你|小心心|玫瑰|火箭|嘉年华|比心|打赏)", "哇谢谢宝子送的礼物，比个小心心给你！", "Host makes a sweet finger-heart gesture with delighted eyes"),
            ("instant_gift_2", "gift", "gift", "(礼物|送你|小心心|玫瑰|火箭|嘉年华|比心|打赏)", "收到你的心意啦，今晚有你陪真好。", "Host clasps hands softly with a genuinely touched radiant smile"),
            ("instant_goodnight_1", "chat", "goodnight", "(晚安|睡觉|下播|明天见|拜拜)", "晚安啦宝子，早点休息明天还在这里等你。", "Host waves goodbye gently with a tender soothing smile"),
            ("instant_goodnight_2", "chat", "goodnight", "(晚安|睡觉|下播|明天见|拜拜)", "快去盖好被子睡个好觉喔，晚安好梦。", "Host smiles softly wishing goodnight warmly"),
        ],
        "ecommerce": [
            ("instant_hello_1", "chat", "hello", "^(?:hi|hello|hey)(?:[!！?？~～.\\s]*$)|^(?:哈喽|你好|您好|晚上好|在吗|嗨)|(刚来|进房|报道)", "欢迎新进直播间的姐妹，点个关注领福利哦！", "Beauty host greets arriving viewers brightly with a lively wave"),
            ("instant_hello_2", "chat", "hello", "^(?:hi|hello|hey)(?:[!！?？~～.\\s]*$)|^(?:哈喽|你好|您好|晚上好|在吗|嗨)|(刚来|进房|报道)", "哈喽宝子晚上好呀，今晚专场护肤超划算！", "Beauty host smiles radiantly welcoming new viewers"),
            ("instant_gift_1", "gift", "gift", "(礼物|送你|小心心|玫瑰|火箭|嘉年华|比心|打赏)", "谢谢宝子点赞送礼！加购的姐妹优先发货哦。", "Beauty host beams happily thanking viewers with a cute hand heart"),
            ("instant_gift_2", "gift", "gift", "(礼物|送你|小心心|玫瑰|火箭|嘉年华|比心|打赏)", "收到玫瑰啦超开心，今天给宝子们加送赠品！", "Beauty host shows delighted surprise clasping fingers gracefully"),
            ("instant_cta_1", "cta", "price_cta", "(多少钱|价格|怎么买|链接|几号|优惠|有券)", "价格已经锁在左下角一号链接啦，拍一发三限时特惠！", "Beauty host gestures smoothly toward the bottom-left corner link"),
            ("instant_cta_2", "cta", "price_cta", "(多少钱|价格|怎么买|链接|几号|优惠|有券)", "左下角一号链接领券立减，库存不多手慢无哦！", "Beauty host nods encouragingly pointing softly down-left"),
        ],
        "gamer": [
            ("instant_hello_1", "chat", "hello", "^(?:hi|hello|hey)(?:[!！?？~～.\\s]*$)|^(?:哈喽|你好|您好|晚上好|在吗|嗨)|(刚来|进房|报道)", "哟欢迎大佬进房！今晚双排上分走起啊！", "Esports streamer grins mischievously giving a cool salute wave"),
            ("instant_hello_2", "chat", "hello", "^(?:hi|hello|hey)(?:[!！?？~～.\\s]*$)|^(?:哈喽|你好|您好|晚上好|在吗|嗨)|(刚来|进房|报道)", "哈喽兄弟们晚上好，这把看我秀翻对面！", "Esports streamer leans slightly with a confident greeting smirk"),
            ("instant_gift_1", "gift", "gift", "(礼物|送你|小心心|玫瑰|火箭|嘉年华|比心|打赏)", "感谢老板投喂！这波必须给你拿个五杀回礼！", "Esports streamer gives a playful finger-gun or mini heart thanking for gifts"),
            ("instant_gift_2", "gift", "gift", "(礼物|送你|小心心|玫瑰|火箭|嘉年华|比心|打赏)", "谢谢大哥刷的礼物，排面拉满冲冲冲！", "Esports streamer pumps one hand happily thanking the donor"),
            ("instant_hype_gg_1", "chat", "hype_gg", "(666|牛逼|nb|帅|gg|漂亮|绝了)", "漂亮！这波极限操作帅不帅？公屏六六六刷起来！", "Esports streamer cheers excitedly with bright eyes and hyped fist pump"),
            ("instant_hype_gg_2", "chat", "hype_gg", "(666|牛逼|nb|帅|gg|漂亮|绝了)", "必须拿捏好吧！下波团战直接接管比赛！", "Esports streamer smirks proudly raising chin after a big play"),
        ],
    }[use_theme]

    reply_lines = {
        "midnight": [
            "哈哈看到你的弹幕啦，今晚不管多忙都记得先歇一口气喔。",
            "这个话题我接住啦，能在这里陪你聊会儿天真的超开心。",
        ],
        "ecommerce": [
            "宝子问得太准啦，这款精华上脸特别清爽不黏腻，敏敏肌放心冲。",
            "左下角一号链接现在拍立减还送旅行装，库存不多先锁单喔！",
        ],
        "gamer": [
            "收到弹幕啦兄弟，下把开黑缺个给力队友就等你上车了。",
            "放心吧这局手感火热，看我待会直接把对面全部拿捏住！",
        ],
    }[use_theme]

    idle_tasks = [
        _gen_vid(cid, anchor_path_map[sa], anchor_path_map[ea], p, dur_s, keep_audio=False)
        for cid, _l, _r, _t, _w, _c, dur_s, sa, ea, p in theme_idle_prompts
    ]
    dock_task = _gen_vid(
        "dock_to_listen",
        f_home_png,
        f_listen_png,
        "Host smoothly transitions from her relaxed posture into her attentive close-up listening pose, single unbroken shot, locked framing, no dialogue.",
        3.0,
        keep_audio=False,
    )
    return_dock_task = _gen_vid(
        "return_to_home",
        f_listen_png,
        f_home_png,
        "Host smoothly transitions back from her close-up listening pose to her relaxed resting posture, single unbroken shot, locked framing, no dialogue.",
        3.0,
        keep_audio=False,
    )
    wait_task = _gen_vid(
        "wait_listen",
        f_listen_png,
        f_listen_png,
        "Host holds the close-up attentive listening pose with natural blinking and subtle micro-nod, single unbroken shot, no dialogue.",
        4.0,
        keep_audio=False,
    )
    instant_tasks = [
        _gen_speaking_clip(cid, f_home_png, f_home_png, action_desc, txt, 4.0)
        for cid, _e, _i, _pat, txt, action_desc in instant_specs_full
    ]
    reply_tasks = [
        _gen_speaking_clip(
            f"demo_live_reply_{idx}",
            f_listen_png,
            f_home_png,
            "Starting cleanly from the attentive listening pose, she expresses warmly",
            txt,
            5.0,
        )
        for idx, txt in enumerate(reply_lines, 1)
    ]

    idle_durs = await asyncio.gather(*idle_tasks)
    dock_dur = await dock_task
    return_dock_dur = await return_dock_task
    wait_dur = await wait_task
    instant_durs = await asyncio.gather(*instant_tasks)
    reply_durs = await asyncio.gather(*reply_tasks)

    # Re-lock anchor snapshots from generated video boundary frames so MAD QA is exact
    extract_frame(clips_dir / "calm_steady_breath.mp4", 0, f_home_png)
    extract_frame(clips_dir / "dock_to_listen.mp4", "last", f_listen_png)

    idle_nodes = [
        IdleNodeEntry(
            id=cid,
            label=label,
            role=role,
            tier=tier,
            weight=weight,
            cooldown_sec=cooldown,
            clip_url=f"/packs/{pack_id}/clips/{cid}.mp4",
            start_anchor=sa,
            end_anchor=ea,
            duration_sec=dur,
        )
        for (cid, label, role, tier, weight, cooldown, _dur_s, sa, ea, _p), dur in zip(theme_idle_prompts, idle_durs)
    ]
    instant_clips = [
        InstantClipSpec(
            id=cid,
            event=ev,
            intent=intent,
            pattern=pat,
            text=txt,
            clip_url=f"/packs/{pack_id}/clips/{cid}.mp4",
            start_anchor="F_home",
            end_anchor="F_home",
            duration_sec=dur,
        )
        for (cid, ev, intent, pat, txt, _desc), dur in zip(instant_specs_full, instant_durs)
    ]
    demo_replies = [
        {
            "id": f"demo_live_reply_{idx}",
            "clip_url": f"/packs/{pack_id}/clips/demo_live_reply_{idx}.mp4",
            "text": txt,
            "duration_sec": str(dur),
        }
        for idx, (txt, dur) in enumerate(zip(reply_lines, reply_durs), 1)
    ]

    manifest = AnchorGraphManifest(
        pack_id=pack_id,
        title=meta["title"],
        scenario_id=meta["scenario_id"],
        style_id=meta["style_id"],
        framing_id="vertical_9_16",
        topology_id="standard_dual",
        persona_id=meta["persona_id"],
        skin_id=meta["skin_id"],
        ratio="9:16",
        width=DEMO_W,
        height=DEMO_H,
        is_demo=True,
        render_engine=f"{'vertex' if vertex_project else 'gemini'}:{video_model}+native_audio",
        anchors={
            "F_home": AnchorSpec(id="F_home", image_url=f"/packs/{pack_id}/anchors/F_home.png", width=DEMO_W, height=DEMO_H),
            "F_listen": AnchorSpec(id="F_listen", image_url=f"/packs/{pack_id}/anchors/F_listen.png", width=DEMO_W, height=DEMO_H),
        },
        idle_nodes=idle_nodes,
        dock_transitions=[
            DockEdgeEntry(
                id="dock_to_listen",
                from_anchor="F_home",
                to_anchor="F_listen",
                clip_url=f"/packs/{pack_id}/clips/dock_to_listen.mp4",
                duration_sec=dock_dur,
            ),
            DockEdgeEntry(
                id="return_to_home",
                from_anchor="F_listen",
                to_anchor="F_home",
                clip_url=f"/packs/{pack_id}/clips/return_to_home.mp4",
                duration_sec=return_dock_dur,
            ),
        ],
        wait_listen=MotionClipEntry(
            id="wait_listen",
            kind="wait",
            clip_url=f"/packs/{pack_id}/clips/wait_listen.mp4",
            start_anchor="F_listen",
            end_anchor="F_listen",
            duration_sec=wait_dur,
            muted=True,
        ),
        instant_clips=instant_clips,
        demo_live_replies=demo_replies,
    )
    (pack_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    audit_pack(pack_dir, mad_threshold=28.0)

    if save_to_starter_assets:
        prebuilt_dir = get_repo_root() / "assets" / "starter_packs" / pack_id
        shutil.rmtree(prebuilt_dir, ignore_errors=True)
        prebuilt_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pack_dir / "manifest.json", prebuilt_dir / "manifest.json")
        shutil.copytree(anchors_dir, prebuilt_dir / "anchors", dirs_exist_ok=True)
        prebuilt_clips_dir = prebuilt_dir / "clips"
        prebuilt_clips_dir.mkdir(parents=True, exist_ok=True)
        ref_urls: list[str] = [
            *(n.clip_url for n in manifest.idle_nodes),
            *(e.clip_url for e in manifest.dock_transitions),
            *((manifest.wait_listen.clip_url,) if manifest.wait_listen else ()),
            *(c.clip_url for c in manifest.instant_clips),
            *(str(r.get("clip_url", "")) for r in manifest.demo_live_replies if r.get("clip_url")),
        ]
        for url in ref_urls:
            fname = Path(url).name
            src_clip = clips_dir / fname
            if fname and src_clip.is_file():
                shutil.copy2(src_clip, prebuilt_clips_dir / fname)

    return pack_dir


def ensure_default_demos(packs_dir: Path | None = None) -> list[Path]:
    """Ensure all 3 photorealistic beauty starter packs exist on disk."""
    base = packs_dir or (get_repo_root() / "packs")
    prebuilt_root = get_repo_root() / "assets" / "starter_packs"
    out: list[Path] = []
    items = list(BEAUTY_PACK_META.items())
    total = len(items)
    for idx, (pack_id, meta) in enumerate(items, 1):
        pdir = base / pack_id
        if not (pdir / "manifest.json").is_file():
            prebuilt_dir = prebuilt_root / pack_id
            if (prebuilt_dir / "manifest.json").is_file():
                print(f"[AnchorLive] [{idx}/{total}] Copying pre-rendered starter pack {pack_id} ...", flush=True)
                shutil.copytree(prebuilt_dir, pdir, dirs_exist_ok=True)
            else:
                print(f"[AnchorLive] [{idx}/{total}] Generating starter pack {pack_id} ...", flush=True)
                generate_demo_pack(pack_id, meta["theme"], packs_dir=base)
        out.append(pdir)
    return out
