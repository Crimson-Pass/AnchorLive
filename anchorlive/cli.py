"""CLI entrypoint for AnchorLive (`anchorlive demo|serve|templates|build|swap|qa|providers`)."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import uvicorn

from anchorlive.config import (
    discover_fablun_cli_key,
    get_repo_root,
    load_config,
    mask_secret,
    resolve_secret,
)
from anchorlive.factory import PackBuilder, PackSwapper, audit_pack, ensure_default_demos
from anchorlive.factory.demo_generator import BEAUTY_PACK_META, render_gemini_demo_pack
from anchorlive.templates import TemplateCompiler, get_registry


def _cmd_demo(args: argparse.Namespace) -> int:
    if args.render_gemini:
        cfg = load_config()
        api_key = resolve_secret(cfg.providers.video.api_key, ("GEMINI_API_KEY", "GOOGLE_API_KEY"))
        if not api_key:
            print("Error: GEMINI_API_KEY is required for --render-gemini. Set GEMINI_API_KEY or configure it in Studio.", file=sys.stderr)
            return 2
        target_packs = [p.strip() for p in (args.packs or "").split(",") if p.strip()] or list(BEAUTY_PACK_META.keys())
        for pid in target_packs:
            if pid not in BEAUTY_PACK_META:
                print(f"Error: Unknown starter pack `{pid}`. Valid: {', '.join(BEAUTY_PACK_META.keys())}", file=sys.stderr)
                return 2
        async def _run_all() -> list[Path]:
            out: list[Path] = []
            for idx, pid in enumerate(target_packs, 1):
                print(f"[AnchorLive] [{idx}/{len(target_packs)}] Rendering real AI starter pack `{pid}` via {args.video_model} + {args.tts_model}...", flush=True)
                pdir = await render_gemini_demo_pack(
                    pid,
                    api_key=api_key,
                    video_model=args.video_model,
                    tts_model=args.tts_model,
                    resolution=args.resolution,
                    save_to_starter_assets=not args.no_save_assets,
                    force=args.force,
                )
                out.append(pdir)
            return out

        packs = asyncio.run(_run_all())
    else:
        packs = ensure_default_demos()
    print(f"Ready demo packs ({len(packs)}):")
    for p in packs:
        print(f"  - {p.name}: {p}")
    if args.generate_only:
        return 0
    cfg = load_config()
    host = args.host or cfg.server.host
    port = args.port or cfg.server.port
    print(f"\nStarting AnchorLive Demo Stage at http://{host}:{port}/stage")
    uvicorn.run("anchorlive.server.app:app", host=host, port=port, reload=False)
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    cfg = load_config()
    host = args.host or cfg.server.host
    port = args.port or cfg.server.port
    ensure_default_demos()
    print(f"AnchorLive Studio: http://{host}:{port}/")
    print(f"AnchorLive Stage : http://{host}:{port}/stage")
    print(f"OBS Clean Source : http://{host}:{port}/obs?skin=obs_clean")
    uvicorn.run("anchorlive.server.app:app", host=host, port=port, reload=False)
    return 0


def _cmd_templates(args: argparse.Namespace) -> int:
    reg = get_registry()
    compiler = TemplateCompiler(reg)
    if args.t_action == "list":
        presets = reg.list_presets(scenario=args.scenario, style=args.style, framing=args.framing)
        for p in presets:
            print(f"{p.id:28s} | {p.scenario:16s} | {p.style:18s} | {p.framing:15s} | {p.topology:13s} | {p.name_zh}")
        print(f"\nTotal presets shown: {len(presets)} (dimensions: {len(reg.scenarios)} scenarios, {len(reg.styles)} styles, {len(reg.framings)} framings, {len(reg.topologies)} topologies, {len(reg.personas)} personas, {len(reg.skins)} skins)")
        return 0

    action_ids = [x.strip() for x in (args.actions or "").split(",") if x.strip()] or None
    bp = compiler.compile(
        preset_id=args.preset,
        scenario_id=args.scenario,
        style_id=args.style,
        framing_id=args.framing,
        topology_id=args.topology,
        persona_id=args.persona,
        skin_id=args.skin,
        subject_prompt=args.subject,
        pack_id=args.pack_id,
        action_ids=action_ids,
        action_pack_size=args.pack_size,
    )
    if args.t_action == "estimate":
        print(json.dumps(bp.cost_estimate.model_dump(), indent=2, ensure_ascii=False))
    else:
        print(bp.model_dump_json(indent=2))
    return 0


def _cmd_actions(args: argparse.Namespace) -> int:
    reg = get_registry()
    items = reg.list_actions(
        category=args.category,
        scenario=args.scenario,
        tier=args.tier,
        kind=args.kind,
        search=args.search,
    )
    for a in items:
        print(f"{a.id:28s} | {a.category:17s} | {a.tier:6s} | w={a.weight:4.0f} cd={a.cooldown_sec:4.0f}s | {a.name_zh}")
    print(f"\nTotal actions shown: {len(items)} / {len(reg.actions)}")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    cfg = load_config()
    compiler = TemplateCompiler(get_registry())
    action_ids = [x.strip() for x in (args.actions or "").split(",") if x.strip()] or None
    bp = compiler.compile(
        preset_id=args.preset,
        scenario_id=args.scenario,
        style_id=args.style,
        framing_id=args.framing,
        topology_id=args.topology,
        persona_id=args.persona,
        skin_id=args.skin,
        subject_prompt=args.subject,
        pack_id=args.pack_id,
        action_ids=action_ids,
        action_pack_size=args.pack_size,
    )
    builder = PackBuilder(cfg)
    ref_img = Path(args.ref_image) if args.ref_image else None
    res = asyncio.run(
        builder.build(
            bp,
            user_reference_image=ref_img,
            dry_run=args.dry_run,
            concurrency=args.concurrency,
        )
    )
    print(res.model_dump_json(indent=2))
    return 0


def _cmd_swap(args: argparse.Namespace) -> int:
    cfg = load_config()
    swapper = PackSwapper(cfg)
    res = asyncio.run(
        swapper.swap_pack(
            source_pack_id=args.source,
            target_pack_id=args.target_pack_id,
            reference_image=Path(args.ref),
            mode=args.mode,
            target_object=args.target_object,
            prompt=args.prompt,
            resolution=args.resolution,
        )
    )
    print(res.model_dump_json(indent=2))
    return 0


def _cmd_qa(args: argparse.Namespace) -> int:
    target = Path(args.pack)
    if not target.is_dir():
        target = get_repo_root() / "packs" / args.pack
    report = audit_pack(target, mad_threshold=args.threshold)
    print(report.model_dump_json(indent=2))
    return 0 if report.passed else 1


def _cmd_providers(_args: argparse.Namespace) -> int:
    cfg = load_config()
    fablun_key = resolve_secret("", ("FABLUN_API_KEY",), check_fablun_cli=True)
    print("AnchorLive Provider Status:")
    print(f"  - Fablun CLI Key (~/.config/fablun/config.json): {'YES' if discover_fablun_cli_key() else 'NO'}")
    print(f"  - Fablun Active Key: {mask_secret(fablun_key) or '(not set — run `npx -y fablun login` for $1.00 free credit)'}")
    print(f"  - Image : {cfg.providers.image.provider} / {cfg.providers.image.model}")
    print(f"  - Video : {cfg.providers.video.provider} / {cfg.providers.video.model} ({cfg.providers.video.resolution})")
    print(f"  - LLM   : {cfg.providers.llm.provider} / {cfg.providers.llm.model}")
    print(f"  - TTS   : {cfg.providers.tts.provider} / {cfg.providers.tts.voice}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="anchorlive", description="AnchorLive CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="Generate zero-key offline demo packs or render real AI packs with Gemini")
    p_demo.add_argument("--generate-only", action="store_true")
    p_demo.add_argument("--render-gemini", action="store_true", help="Use GEMINI_API_KEY (Omni 1.2 Flash + Gemini TTS) to upgrade starter packs to real dynamic AI video + speech")
    p_demo.add_argument("--packs", default="", help="Comma-separated starter pack IDs (default: all 3)")
    p_demo.add_argument("--video-model", default="gemini-omni-1.2-flash")
    p_demo.add_argument("--tts-model", default="gemini-3.8-flash-tts")
    p_demo.add_argument("--resolution", default="720p")
    p_demo.add_argument("--force", action="store_true", help="Ignore cached silent clips and re-render all clips cleanly")
    p_demo.add_argument("--no-save-assets", action="store_true", help="Do not copy rendered starter pack into assets/starter_packs/")
    p_demo.add_argument("--host", default="")
    p_demo.add_argument("--port", type=int, default=0)
    p_demo.set_defaults(func=_cmd_demo)

    p_serve = sub.add_parser("serve", help="Start Web Studio, Live Stage, and OBS server")
    p_serve.add_argument("--host", default="")
    p_serve.add_argument("--port", type=int, default=0)
    p_serve.set_defaults(func=_cmd_serve)

    p_tpl = sub.add_parser("templates", help="List, compile, or estimate cost for template blueprints")
    p_tpl.add_argument("t_action", choices=["list", "compile", "estimate"])
    p_tpl.add_argument("--preset", default=None)
    p_tpl.add_argument("--scenario", default=None)
    p_tpl.add_argument("--style", default=None)
    p_tpl.add_argument("--framing", default=None)
    p_tpl.add_argument("--topology", default=None)
    p_tpl.add_argument("--persona", default=None)
    p_tpl.add_argument("--skin", default=None)
    p_tpl.add_argument("--subject", default=None)
    p_tpl.add_argument("--pack-id", default=None)
    p_tpl.add_argument("--pack-size", choices=["starter_1usd", "lite", "standard", "ultra"], default=None)
    p_tpl.add_argument("--actions", default=None, help="Comma-separated atomic action IDs")
    p_tpl.set_defaults(func=_cmd_templates)

    p_act = sub.add_parser("actions", help="Browse the 188+ atomic motion library")
    p_act.add_argument("a_action", choices=["list"], default="list", nargs="?")
    p_act.add_argument("--category", default=None)
    p_act.add_argument("--scenario", default=None)
    p_act.add_argument("--tier", choices=["calm", "medium", "rare"], default=None)
    p_act.add_argument("--kind", choices=["idle", "wait", "dock", "instant"], default=None)
    p_act.add_argument("--search", default=None)
    p_act.set_defaults(func=_cmd_actions)

    p_build = sub.add_parser("build", help="Build an AnchorGraph character pack from preset or dimensions")
    p_build.add_argument("--preset", default=None)
    p_build.add_argument("--scenario", default=None)
    p_build.add_argument("--style", default=None)
    p_build.add_argument("--framing", default=None)
    p_build.add_argument("--topology", default=None)
    p_build.add_argument("--persona", default=None)
    p_build.add_argument("--skin", default=None)
    p_build.add_argument("--subject", default=None)
    p_build.add_argument("--pack-id", default=None)
    p_build.add_argument("--pack-size", choices=["starter_1usd", "lite", "standard", "ultra"], default=None)
    p_build.add_argument("--actions", default=None, help="Comma-separated atomic action IDs")
    p_build.add_argument("--ref-image", default=None)
    p_build.add_argument("--dry-run", action="store_true")
    p_build.add_argument("--concurrency", type=int, default=3)
    p_build.set_defaults(func=_cmd_build)

    p_swap = sub.add_parser("swap", help="One-photo Character/Product Swap onto an existing pack via Fablun H3 Pro")
    p_swap.add_argument("--source", required=True, help="Source pack ID")
    p_swap.add_argument("--target-pack-id", required=True, help="New pack ID")
    p_swap.add_argument("--ref", required=True, help="Path to reference character or product image")
    p_swap.add_argument("--mode", choices=["character_swap", "preserve_scene"], default="character_swap")
    p_swap.add_argument("--target-object", default="")
    p_swap.add_argument("--prompt", default="")
    p_swap.add_argument("--resolution", default="720p")
    p_swap.set_defaults(func=_cmd_swap)

    p_qa = sub.add_parser("qa", help="Run ffprobe + pixel MAD boundary audit on a pack")
    p_qa.add_argument("pack", help="Pack ID or directory path")
    p_qa.add_argument("--threshold", type=float, default=12.0)
    p_qa.set_defaults(func=_cmd_qa)

    p_prov = sub.add_parser("providers", help="Show active 4-layer provider configuration")
    p_prov.set_defaults(func=_cmd_providers)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
