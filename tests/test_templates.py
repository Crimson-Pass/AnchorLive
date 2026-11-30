"""Tests for 6-dimension YAML catalog, 16 presets, graph invariants, and cost estimation."""
from __future__ import annotations

from anchorlive.templates import TemplateCompiler, TemplateRegistry


def test_dimension_counts_and_presets():
    reg = TemplateRegistry()
    assert len(reg.scenarios) == 8
    assert len(reg.styles) == 7
    assert len(reg.framings) == 5
    assert len(reg.topologies) == 3
    assert len(reg.personas) == 16
    assert len(reg.skins) == 6
    assert len(reg.presets) == 16
    assert len(reg.actions) >= 180
    cats = {a.category for a in reg.actions.values()}
    assert len(cats) == 8


def test_all_16_presets_compile_valid_graphs():
    reg = TemplateRegistry()
    compiler = TemplateCompiler(reg)
    for preset_id in reg.presets:
        bp = compiler.compile(preset_id=preset_id)
        anchor_ids = {a.id for a in bp.anchors}
        assert "F_home" in anchor_ids
        assert len(bp.clips) >= 5
        assert bp.cost_estimate.clip_count == len(bp.clips)
        assert bp.cost_estimate.total_video_sec > 0
        # Every idle & instant clip returns cleanly to an existing anchor
        for clip in bp.clips:
            assert clip.start_anchor in anchor_ids
            assert clip.end_anchor in anchor_ids
        # Standard & Pro topologies include F_listen and dock_to_listen
        if bp.topology.anchor_count >= 2:
            assert "F_listen" in anchor_ids
            assert any(c.kind == "dock" and c.end_anchor == "F_listen" for c in bp.clips)


def test_cross_dimension_custom_combination():
    reg = TemplateRegistry()
    compiler = TemplateCompiler(reg)
    bp = compiler.compile(
        scenario_id="mascot_ip",
        style_id="cyber_neon_y2k",
        framing_id="green_screen_16_9",
        topology_id="pro_tri_anchor",
        persona_id="orange_cat_zh",
        skin_id="obs_clean",
        subject_prompt="Cyberpunk orange tabby wearing neon shades",
        pack_id="Cyber Cat 99",
    )
    assert bp.pack_id == "cyber-cat-99"
    assert bp.framing.width == 1280
    assert bp.framing.height == 720
    assert bp.framing.green_screen is True
    assert {a.id for a in bp.anchors} == {"F_home", "F_listen", "F_action"}
    assert "Cyberpunk orange tabby" in bp.anchors[0].prompt
    assert len(bp.cost_estimate.estimates) == 5


def test_action_pack_sizes_and_custom_action_ids():
    reg = TemplateRegistry()
    compiler = TemplateCompiler(reg)

    bp_starter = compiler.compile(preset_id="midnight-warm-companion", action_pack_size="starter_1usd")
    assert len(bp_starter.clips) == 7
    assert bp_starter.cost_estimate.estimates[0].total_build_usd <= 1.0

    bp_lite = compiler.compile(preset_id="midnight-warm-companion", action_pack_size="lite")
    bp_std = compiler.compile(preset_id="midnight-warm-companion", action_pack_size="standard")
    bp_ultra = compiler.compile(preset_id="midnight-warm-companion", action_pack_size="ultra")
    assert len(bp_lite.clips) < len(bp_std.clips) < len(bp_ultra.clips)
    assert len(bp_ultra.clips) >= 20

    custom_ids = ["calm_steady_breath", "daily_sip_iced_coffee", "gift_mega_overhead_heart"]
    bp_custom = compiler.compile(preset_id="midnight-warm-companion", action_ids=custom_ids)
    compiled_ids = {c.id for c in bp_custom.clips}
    assert set(custom_ids) <= compiled_ids
    assert any(c.kind == "dock" for c in bp_custom.clips)
