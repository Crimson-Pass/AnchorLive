"""FastAPI TestClient tests for Studio, Stage, OBS, REST APIs, and WebSockets."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from anchorlive.server import create_app


def test_server_pages_templates_packs_and_live_ws(tmp_path: Path):
    app = create_app(packs_dir=tmp_path / "packs", config_path=tmp_path / "config.yaml", auto_generate_demos=True)
    with TestClient(app) as client:
        # HTML pages
        assert client.get("/").status_code == 200
        assert client.get("/stage").status_code == 200
        assert client.get("/obs").status_code == 200

        # Health & Templates
        health = client.get("/api/health").json()
        assert health["ok"] is True
        assert health["presets_count"] == 16
        assert health["packs_count"] == 3
        assert health["actions_count"] >= 180

        dims = client.get("/api/templates/dimensions").json()
        assert len(dims["scenarios"]) == 8
        assert len(dims["skins"]) == 6
        assert len(dims["actions"]) >= 180

        acts = client.get("/api/templates/actions", params={"category": "emotion_gift", "tier": "medium"}).json()
        assert acts["total"] >= 20

        presets = client.get("/api/templates/presets", params={"scenario": "mascot_ip"}).json()["presets"]
        assert len(presets) == 2

        compiled = client.post(
            "/api/templates/compile",
            json={"preset_id": "orange-cat-streamer", "action_pack_size": "ultra"},
        ).json()
        assert compiled["pack_id"] == "orange-cat-streamer"
        assert len(compiled["clips"]) >= 20

        compiled_pick = client.post(
            "/api/templates/compile",
            json={
                "preset_id": "midnight-warm-companion",
                "action_ids": ["calm_steady_breath", "daily_sip_warm_mug", "gift_mega_overhead_heart"],
            },
        ).json()
        assert {"calm_steady_breath", "daily_sip_warm_mug", "gift_mega_overhead_heart"} <= {
            c["id"] for c in compiled_pick["clips"]
        }

        est = client.post("/api/templates/estimate", json={"preset_id": "beauty-ecommerce-host"}).json()
        assert len(est["cost_estimate"]["estimates"]) == 5

        # Packs & QA
        packs = client.get("/api/packs").json()["packs"]
        ids = {p["pack_id"] for p in packs}
        assert {"demo-midnight-linxi", "demo-beauty-joanne", "demo-gamer-kiko"} <= ids
        assert all(p["total_duration_sec"] > 0 for p in packs)

        qa = client.post("/api/packs/demo-midnight-linxi/qa").json()
        assert qa["passed"] is True

        # Providers status & zero-spend test endpoint (no secrets leaked)
        pstatus = client.get("/api/providers/status").json()
        assert "fablun" in pstatus
        assert "ready_for_mode2" in pstatus

        ptest = client.post(
            "/api/providers/test",
            json={"video_provider": "fal", "video_api_key": "", "tts_provider": "edge_tts"},
        ).json()
        assert "checks" in ptest and len(ptest["checks"]) == 3

        # Mode 1 (preset_only) unmatched danmaku falls back cleanly with upgrade hint + explicit clip_id
        r_m1_fallback = client.post(
            "/api/live/chat",
            json={"user": "Mia", "text": "今天猫猫可太可爱啦", "event": "chat", "mode": "preset_only"},
        ).json()
        assert r_m1_fallback["type"] == "instant_action"
        assert r_m1_fallback["mode"] == "preset_fallback"
        assert r_m1_fallback.get("upgrade_hint")

        r_m1_clip = client.post(
            "/api/live/chat",
            json={"user": "Mia", "text": "礼物", "event": "gift", "mode": "preset_only", "clip_id": "instant_gift"},
        ).json()
        assert r_m1_clip["type"] == "instant_action"
        assert r_m1_clip["clip_id"].startswith("instant_gift")

        # Mode 2 visual config update persists to tmp config_path and flips ready_for_mode2
        cfg_res = client.post(
            "/api/config",
            json={"video_provider": "fal", "video_model": "wan-flf2v", "video_api_key": "dummy-fal-test-key"},
        ).json()
        assert cfg_res["ok"] is True
        assert cfg_res["status"]["ready_for_mode2"] is True

        # Live runtime: instant preset hit + forced live reply (dock flow) + moderation block
        r_hi = client.post("/api/live/chat", json={"user": "Mia", "text": "哈喽晚上好", "event": "chat"}).json()
        assert r_hi["type"] == "instant_action"
        assert r_hi["intent"] == "hello"

        r_live = client.post("/api/live/chat", json={"user": "Mia", "text": "今天工作有点累", "event": "chat", "force_live": True}).json()
        assert r_live["type"] == "live_reply"
        assert r_live["start_anchor"] == "F_listen"
        assert r_live["end_anchor"] == "F_home"

        r_mod = client.post("/api/live/chat", json={"user": "Spam", "text": "加微信群领取福利", "event": "chat"}).json()
        assert r_mod["type"] == "moderation_blocked"

        # WebSocket danmaku & studio
        with client.websocket_connect("/ws/danmaku") as ws:
            ws.send_json({"user": "Leo", "text": "送你小玫瑰", "event": "gift"})
            msg = ws.receive_json()
            assert msg["type"] == "instant_action"
            assert msg["intent"] == "gift"

        with client.websocket_connect("/ws/studio") as ws_s:
            hello = ws_s.receive_json()
            assert hello["type"] == "hello"


def test_instant_variant_rotation_never_repeats_consecutive(tmp_path: Path):
    import asyncio
    from anchorlive.config import AnchorLiveConfig
    from anchorlive.runtime import LiveSessionManager
    from anchorlive.templates.schema import AnchorGraphManifest, AnchorSpec, IdleNodeEntry, InstantClipSpec

    pdir = tmp_path / "packs" / "multi-var"
    pdir.mkdir(parents=True)
    manifest = AnchorGraphManifest(
        pack_id="multi-var",
        title="Multi Variant Host",
        scenario_id="companion_night",
        style_id="cinematic_warm",
        framing_id="vertical_9_16",
        topology_id="standard_dual",
        persona_id="warm_confidant_zh",
        skin_id="douyin_mobile",
        anchors={"F_home": AnchorSpec(id="F_home", image_url="/packs/multi-var/anchors/F_home.png", width=480, height=854)},
        idle_nodes=[
            IdleNodeEntry(
                id="idle_1",
                label="Idle",
                clip_url="/packs/multi-var/clips/idle_1.mp4",
                start_anchor="F_home",
                end_anchor="F_home",
                duration_sec=4.0,
            )
        ],
        instant_clips=[
            InstantClipSpec(
                id="instant_hello_1",
                event="chat",
                intent="hello",
                pattern="晚上好",
                text="晚上好呀 1",
                clip_url="/packs/multi-var/clips/hello_1.mp4",
                start_anchor="F_home",
                end_anchor="F_home",
                duration_sec=4.0,
            ),
            InstantClipSpec(
                id="instant_hello_2",
                event="chat",
                intent="hello",
                pattern="晚上好",
                text="晚上好呀 2",
                clip_url="/packs/multi-var/clips/hello_2.mp4",
                start_anchor="F_home",
                end_anchor="F_home",
                duration_sec=4.0,
            ),
        ],
    )
    (pdir / "manifest.json").write_text(manifest.model_dump_json(), encoding="utf-8")

    mgr = LiveSessionManager(AnchorLiveConfig(), packs_dir=tmp_path / "packs")
    mgr.select_pack("multi-var")

    r1 = asyncio.run(mgr.handle_danmaku(user="A", text="晚上好", event="chat", mode="preset_only", clip_id="instant_hello_1"))
    r2 = asyncio.run(mgr.handle_danmaku(user="A", text="晚上好", event="chat", mode="preset_only", clip_id="instant_hello_1"))
    r3 = asyncio.run(mgr.handle_danmaku(user="B", text="晚上好", event="chat", mode="preset_only"))
    assert r1["clip_id"] != r2["clip_id"]
    assert r2["clip_id"] != r3["clip_id"]
