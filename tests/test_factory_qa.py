"""Tests for PackBuilder dry-run, procedural demo pack generation, and pixel MAD seam QA."""
from __future__ import annotations

import asyncio
from pathlib import Path

from anchorlive.config import AnchorLiveConfig, get_repo_root
from anchorlive.factory import PackBuilder, audit_pack, ensure_default_demos, generate_demo_pack, has_audio_stream
from anchorlive.templates import TemplateCompiler


def test_pack_builder_dry_run(tmp_path: Path):
    cfg = AnchorLiveConfig()
    bp = TemplateCompiler().compile(preset_id="midnight-warm-companion", pack_id="dry-test")
    builder = PackBuilder(cfg, packs_dir=tmp_path)
    res = asyncio.run(builder.build(bp, dry_run=True))
    assert res.dry_run is True
    assert (tmp_path / "dry-test" / "blueprint.json").is_file()


def test_three_beauty_starter_packs_and_colab_notebook(tmp_path: Path):
    import json

    packs = ensure_default_demos(packs_dir=tmp_path)
    assert [p.name for p in packs] == [
        "demo-midnight-linxi",
        "demo-beauty-joanne",
        "demo-gamer-kiko",
    ]
    for pack_dir in packs:
        mpath = pack_dir / "manifest.json"
        assert mpath.is_file()
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        engine = str(mdata.get("render_engine") or "")
        threshold = 28.0 if engine.startswith(("gemini:", "vertex:")) else 3.0
        report = audit_pack(pack_dir, mad_threshold=threshold)
        assert report.passed is True
        assert report.clip_count >= 11
        assert report.max_observed_mad <= threshold

    nb_path = get_repo_root() / "colab" / "AnchorLive_Wan21_FLF2V_Beauty_Builder.ipynb"
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    assert len(nb["cells"]) >= 5

    # Verify audio stream detection distinguishes silent idle vs spoken instant clips
    linxi_dir = packs[0]
    linxi_manifest = json.loads((linxi_dir / "manifest.json").read_text(encoding="utf-8"))
    first_instant_rel = linxi_manifest["instant_clips"][0]["clip_url"].split("/packs/demo-midnight-linxi/", 1)[1]
    assert has_audio_stream(linxi_dir / "clips" / "calm_steady_breath.mp4") is False
    assert has_audio_stream(linxi_dir / first_instant_rel) is True
