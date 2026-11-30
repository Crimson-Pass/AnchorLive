"""Template registry, multi-dimension filter, blueprint compiler, and cost estimator."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from anchorlive.config import get_repo_root
from .schema import (
    ActionSpec,
    CompiledAnchorJob,
    CompiledBlueprint,
    CompiledClipJob,
    CostEstimate,
    CostLineItem,
    FramingSpec,
    PersonaSpec,
    PresetBundle,
    ScenarioSpec,
    SkinSpec,
    StyleSpec,
    TopologySpec,
)


def _load_yaml_list(path: Path, key: str) -> list[dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = data.get(key)
    if not isinstance(items, list):
        raise ValueError(f"Expected list at key `{key}` in {path}")
    return items


class TemplateRegistry:
    """In-memory index of all 6 dimensions + 16 curated presets."""

    def __init__(self, templates_dir: Path | None = None) -> None:
        self.templates_dir = templates_dir or (get_repo_root() / "templates")
        dim_dir = self.templates_dir / "dimensions"

        self.scenarios: dict[str, ScenarioSpec] = {
            s.id: s for s in (ScenarioSpec.model_validate(x) for x in _load_yaml_list(dim_dir / "scenarios.yaml", "scenarios"))
        }
        self.styles: dict[str, StyleSpec] = {
            s.id: s for s in (StyleSpec.model_validate(x) for x in _load_yaml_list(dim_dir / "styles.yaml", "styles"))
        }
        self.framings: dict[str, FramingSpec] = {
            f.id: f for f in (FramingSpec.model_validate(x) for x in _load_yaml_list(dim_dir / "framings.yaml", "framings"))
        }
        self.topologies: dict[str, TopologySpec] = {
            t.id: t for t in (TopologySpec.model_validate(x) for x in _load_yaml_list(dim_dir / "topologies.yaml", "topologies"))
        }
        self.personas: dict[str, PersonaSpec] = {
            p.id: p for p in (PersonaSpec.model_validate(x) for x in _load_yaml_list(dim_dir / "personas.yaml", "personas"))
        }
        self.skins: dict[str, SkinSpec] = {
            s.id: s for s in (SkinSpec.model_validate(x) for x in _load_yaml_list(dim_dir / "skins.yaml", "skins"))
        }
        self.presets: dict[str, PresetBundle] = {
            p.id: p for p in (PresetBundle.model_validate(x) for x in _load_yaml_list(self.templates_dir / "presets.yaml", "presets"))
        }
        actions_path = dim_dir / "actions.yaml"
        self.actions: dict[str, ActionSpec] = (
            {
                a.id: a
                for a in (ActionSpec.model_validate(x) for x in _load_yaml_list(actions_path, "actions"))
            }
            if actions_path.is_file()
            else {}
        )

    def list_dimensions(self) -> dict[str, Any]:
        cats: dict[str, int] = {}
        for a in self.actions.values():
            cats[a.category] = cats.get(a.category, 0) + 1
        return {
            "scenarios": [s.model_dump() for s in self.scenarios.values()],
            "styles": [s.model_dump() for s in self.styles.values()],
            "framings": [f.model_dump() for f in self.framings.values()],
            "topologies": [t.model_dump() for t in self.topologies.values()],
            "personas": [p.model_dump() for p in self.personas.values()],
            "skins": [s.model_dump() for s in self.skins.values()],
            "actions": [a.model_dump() for a in self.actions.values()],
            "action_categories": [{"id": k, "count": v} for k, v in cats.items()],
        }

    def list_actions(
        self,
        *,
        category: str | None = None,
        scenario: str | None = None,
        tier: str | None = None,
        kind: str | None = None,
        search: str | None = None,
    ) -> list[ActionSpec]:
        out: list[ActionSpec] = []
        q = (search or "").strip().lower()
        for act in self.actions.values():
            if category and act.category != category:
                continue
            if tier and act.tier != tier:
                continue
            if kind and act.kind != kind:
                continue
            if scenario and "*" not in act.compatible_scenarios and scenario not in act.compatible_scenarios:
                continue
            if q:
                hay = f"{act.id} {act.name_zh} {act.name_en} {act.category} {' '.join(act.tags)}".lower()
                if q not in hay:
                    continue
            out.append(act)
        return out

    def list_presets(
        self,
        *,
        scenario: str | None = None,
        style: str | None = None,
        framing: str | None = None,
        topology: str | None = None,
        search: str | None = None,
    ) -> list[PresetBundle]:
        out: list[PresetBundle] = []
        q = (search or "").strip().lower()
        for preset in self.presets.values():
            if scenario and preset.scenario != scenario:
                continue
            if style and preset.style != style:
                continue
            if framing and preset.framing != framing:
                continue
            if topology and preset.topology != topology:
                continue
            if q:
                hay = " ".join(
                    [
                        preset.id,
                        preset.name_zh,
                        preset.name_en,
                        preset.description_zh,
                        preset.description_en,
                        " ".join(preset.tags),
                    ]
                ).lower()
                if q not in hay:
                    continue
            out.append(preset)
        return out


class TemplateCompiler:
    """Compiles a preset or custom 6-dimension selection into an executable anchor-graph blueprint."""

    def __init__(self, registry: TemplateRegistry | None = None) -> None:
        self.registry = registry or get_registry()

    @staticmethod
    def _slugify(value: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
        return clean or "custom-pack"

    def estimate_cost(
        self,
        anchors: list[CompiledAnchorJob],
        clips: list[CompiledClipJob],
        framing: FramingSpec,
    ) -> CostEstimate:
        total_sec = round(sum(c.duration_sec for c in clips), 1)
        anchor_count = len(anchors)
        clip_count = len(clips)

        # Transparent pricing estimates using documented Fablun & industry rates
        h3_video_rate = 0.052 if framing.h3_resolution == "720p" else 0.025
        fablun_480_vid = round(total_sec * 0.025, 3)
        fablun_img = round(anchor_count * 0.03, 3)
        fablun_h3_vid = round(total_sec * h3_video_rate, 2)

        fablun_swap_rate = 0.052 if framing.h3_resolution == "720p" else 0.025
        fablun_swap_vid = round(total_sec * fablun_swap_rate, 2)

        fal_img = round(anchor_count * 0.04, 3)
        fal_vid = round(total_sec * 0.04, 2)  # ~0.04/s minimax turbo reference

        rem_credit = round(1.00 - fablun_480_vid, 3)
        starter_note = (
            f"Fits inside Fablun $1.00 free starter credit (${rem_credit:.3f} left for live replies)."
            if fablun_480_vid <= 1.0
            else "Use starter_1usd (7 clips) to fit inside Fablun $1.00 free credit."
        )

        items = [
            CostLineItem(
                provider_label="Fablun $1 Free Starter (H3 Pro 480p · $0.025/s)",
                image_cost_usd=0.0,
                video_cost_usd=fablun_480_vid,
                total_build_usd=fablun_480_vid,
                per_live_reply_usd=0.125,
                hourly_idle_usd=0.0,
                notes=starter_note,
            ),
            CostLineItem(
                provider_label="Fablun One-Key (H3 Pro 720p + FLUX 3)",
                image_cost_usd=fablun_img,
                video_cost_usd=fablun_h3_vid,
                total_build_usd=round(fablun_img + fablun_h3_vid, 2),
                per_live_reply_usd=round(5.0 * h3_video_rate, 3),
                hourly_idle_usd=0.0,
                notes="Single API key & shared USD balance across 19+ models.",
            ),
            CostLineItem(
                provider_label="Fablun H3 Pro Swap (Character/Product Swap)",
                image_cost_usd=0.0,
                video_cost_usd=fablun_swap_vid,
                total_build_usd=fablun_swap_vid,
                per_live_reply_usd=round(5.0 * fablun_swap_rate, 3),
                hourly_idle_usd=0.0,
                notes="Upload 1 photo to re-skin any existing motion-graph pack at $0.025/s (480p) or $0.052/s (720p).",
            ),
            CostLineItem(
                provider_label="BYO Cloud (fal.ai / WaveSpeed / Kling)",
                image_cost_usd=fal_img,
                video_cost_usd=fal_vid,
                total_build_usd=round(fal_img + fal_vid, 2),
                per_live_reply_usd=0.20,
                hourly_idle_usd=0.0,
                notes="Bring your own provider API keys; zero markup.",
            ),
            CostLineItem(
                provider_label="Local ComfyUI (Wan 2.2 / FLUX on local GPU)",
                image_cost_usd=0.0,
                video_cost_usd=0.0,
                total_build_usd=0.0,
                per_live_reply_usd=0.0,
                hourly_idle_usd=0.0,
                notes="100% free local generation via included ComfyUI workflow templates.",
            ),
        ]
        return CostEstimate(
            clip_count=clip_count,
            total_video_sec=total_sec,
            anchor_count=anchor_count,
            estimates=items,
        )

    def compile(
        self,
        *,
        preset_id: str | None = None,
        scenario_id: str | None = None,
        style_id: str | None = None,
        framing_id: str | None = None,
        topology_id: str | None = None,
        persona_id: str | None = None,
        skin_id: str | None = None,
        subject_prompt: str | None = None,
        pack_id: str | None = None,
        action_ids: list[str] | None = None,
        action_pack_size: str | None = None,
    ) -> CompiledBlueprint:
        reg = self.registry
        preset: PresetBundle | None = None
        if preset_id:
            if preset_id not in reg.presets:
                raise KeyError(f"Unknown preset_id: {preset_id}")
            preset = reg.presets[preset_id]

        sc_id = scenario_id or (preset.scenario if preset else "companion_night")
        st_id = style_id or (preset.style if preset else "cinematic_warm")
        fr_id = framing_id or (preset.framing if preset else "vertical_9_16")
        tp_id = topology_id or (preset.topology if preset else "standard_dual")
        pe_id = persona_id or (preset.persona if preset else "warm_confidant_zh")
        sk_id = skin_id or (preset.skin if preset else "douyin_mobile")

        if sc_id not in reg.scenarios:
            raise KeyError(f"Unknown scenario_id: {sc_id}")
        if st_id not in reg.styles:
            raise KeyError(f"Unknown style_id: {st_id}")
        if fr_id not in reg.framings:
            raise KeyError(f"Unknown framing_id: {fr_id}")
        if tp_id not in reg.topologies:
            raise KeyError(f"Unknown topology_id: {tp_id}")
        if pe_id not in reg.personas:
            raise KeyError(f"Unknown persona_id: {pe_id}")
        if sk_id not in reg.skins:
            raise KeyError(f"Unknown skin_id: {sk_id}")

        scenario = reg.scenarios[sc_id]
        style = reg.styles[st_id]
        framing = reg.framings[fr_id]
        topology = reg.topologies[tp_id]
        persona = reg.personas[pe_id]
        skin = reg.skins[sk_id]

        subject = (
            (subject_prompt or "").strip()
            or (preset.subject_prompt if preset else "")
            or (scenario.default_subject_en if persona.language == "en" else scenario.default_subject_zh)
        )

        resolved_pack_id = self._slugify(
            pack_id or (preset.id if preset else f"{sc_id}-{st_id}-{tp_id}")
        )

        # 1. Select anchors based on topology
        allowed_anchors = {"F_home"}
        if topology.anchor_count >= 2:
            allowed_anchors.add("F_listen")
        if topology.include_action_anchor:
            allowed_anchors.add("F_action")

        anchor_jobs: list[CompiledAnchorJob] = []
        for a in scenario.anchors:
            if a.id not in allowed_anchors:
                continue
            full_prompt = (
                f"{subject}, {a.pose_prompt}, {framing.composition_prompt}, "
                f"{style.image_positive}, {style.lighting}"
            )
            anchor_jobs.append(
                CompiledAnchorJob(
                    id=a.id,
                    label_zh=a.label_zh,
                    label_en=a.label_en,
                    derive_from=a.derive_from if a.derive_from in allowed_anchors else "",
                    prompt=full_prompt,
                    negative_prompt=style.image_negative,
                    width=framing.width,
                    height=framing.height,
                    ratio=framing.ratio,
                )
            )

        compiled_anchor_ids = {a.id for a in anchor_jobs}
        has_listen = "F_listen" in compiled_anchor_ids

        # 2. Build clips (custom action_ids, action_pack_size, or scenario defaults)
        clip_jobs: list[CompiledClipJob] = []
        rule_by_intent = {r.intent: r.pattern for r in persona.intent_rules}

        def _job_from_action(act: ActionSpec) -> CompiledClipJob:
            s_anc = act.start_anchor if act.start_anchor in compiled_anchor_ids else "F_home"
            e_anc = act.end_anchor if act.end_anchor in compiled_anchor_ids else "F_home"
            line = act.default_line_en if persona.language == "en" else act.default_line_zh
            return CompiledClipJob(
                id=act.id,
                kind=act.kind,
                role=act.role,
                tier=act.tier,
                weight=act.weight,
                cooldown_sec=act.cooldown_sec,
                category=act.category,
                gift_tier=act.gift_tier,
                intent=act.intent,
                event=act.event,
                pattern=rule_by_intent.get(act.intent, "") if act.intent else "",
                label_zh=act.name_zh,
                label_en=act.name_en,
                start_anchor=s_anc,
                end_anchor=e_anc,
                duration_sec=act.duration_sec,
                prompt=f"{act.motion_prompt} {style.video_consistency_suffix}",
                speech_text=line,
                muted=(act.kind != "instant"),
            )

        if action_ids:
            seen_ids: set[str] = set()
            for aid in action_ids:
                if aid not in reg.actions:
                    raise KeyError(f"Unknown action_id: {aid}")
                if aid in seen_ids:
                    continue
                seen_ids.add(aid)
                clip_jobs.append(_job_from_action(reg.actions[aid]))
            # Ensure at least 1 idle clip exists
            if not any(c.kind == "idle" for c in clip_jobs):
                calm_default = reg.actions.get("calm_steady_breath")
                if calm_default:
                    clip_jobs.insert(0, _job_from_action(calm_default))
        elif action_pack_size:
            size = action_pack_size.lower().strip()
            quotas = {
                "starter_1usd": {"calm": 2, "medium_idle": 1, "rare_idle": 0, "thinking": 1, "instant": 2},
                "lite": {"calm": 2, "medium_idle": 1, "rare_idle": 0, "thinking": 1, "instant": 2},
                "standard": {"calm": 3, "medium_idle": 3, "rare_idle": 1, "thinking": 2, "instant": 3},
                "ultra": {"calm": 5, "medium_idle": 6, "rare_idle": 3, "thinking": 2, "instant": 6},
            }.get(size)
            if quotas is None:
                raise KeyError(f"Unknown action_pack_size: {action_pack_size}")

            compat_actions = reg.list_actions(scenario=sc_id)
            # Prioritize scenario-specific actions before generic "*" actions
            compat_actions.sort(key=lambda a: (0 if sc_id in a.compatible_scenarios else 1, a.id))
            picked_ids: set[str] = set()

            def _pick(pred, limit: int) -> None:
                count = 0
                for a in compat_actions:
                    if count >= limit:
                        break
                    if a.id in picked_ids:
                        continue
                    if a.start_anchor not in compiled_anchor_ids or a.end_anchor not in compiled_anchor_ids:
                        continue
                    if pred(a):
                        picked_ids.add(a.id)
                        clip_jobs.append(_job_from_action(a))
                        count += 1

            _pick(lambda a: a.kind == "idle" and a.tier == "calm" and a.role == "idle", quotas["calm"])
            _pick(lambda a: a.kind == "idle" and a.role == "thinking", quotas["thinking"])
            _pick(lambda a: a.kind == "idle" and a.tier == "medium" and a.role == "idle", quotas["medium_idle"])
            _pick(lambda a: a.kind == "idle" and a.tier == "rare" and a.role == "idle", quotas["rare_idle"])
            # For instants: ensure hello + gift coverage first
            _pick(lambda a: a.kind == "instant" and a.intent == "hello", 1)
            _pick(lambda a: a.kind == "instant" and a.event == "gift", 2 if size == "ultra" else 1)
            _pick(lambda a: a.kind == "instant", max(0, quotas["instant"] - sum(1 for c in clip_jobs if c.kind == "instant")))
        else:
            # Default scenario compilation + calm baseline idle for natural pacing
            calm_base = reg.actions.get("calm_steady_breath")
            if calm_base is not None:
                clip_jobs.append(_job_from_action(calm_base))

            for idle in scenario.idle_actions[: topology.idle_count]:
                clip_jobs.append(
                    CompiledClipJob(
                        id=idle.id,
                        kind="idle",
                        role=idle.role,
                        tier="medium" if idle.role == "idle" else "calm",
                        weight=25.0 if idle.role == "idle" else 35.0,
                        cooldown_sec=20.0 if idle.role == "idle" else 8.0,
                        label_zh=idle.label_zh,
                        label_en=idle.label_en,
                        start_anchor="F_home",
                        end_anchor="F_home",
                        duration_sec=idle.duration_sec,
                        prompt=f"{idle.motion_prompt} {style.video_consistency_suffix}",
                        muted=True,
                    )
                )

            for inst in scenario.instant_clips[: topology.instant_count]:
                s_anchor = inst.start_anchor if inst.start_anchor in compiled_anchor_ids else "F_home"
                e_anchor = inst.end_anchor if inst.end_anchor in compiled_anchor_ids else "F_home"
                line = inst.default_line_en if persona.language == "en" else inst.default_line_zh
                clip_jobs.append(
                    CompiledClipJob(
                        id=inst.id,
                        kind="instant",
                        role="instant",
                        tier="medium",
                        weight=25.0,
                        intent=inst.intent,
                        event=inst.event,
                        pattern=rule_by_intent.get(inst.intent, ""),
                        label_zh=inst.label_zh,
                        label_en=inst.label_en,
                        start_anchor=s_anchor,
                        end_anchor=e_anchor,
                        duration_sec=inst.duration_sec,
                        prompt=f"{inst.motion_prompt} {style.video_consistency_suffix}",
                        speech_text=line,
                        muted=False,
                    )
                )

        # Guarantee at least one thinking role clip if topology >= standard_dual
        if clip_jobs and not any(c.role == "thinking" and c.kind == "idle" for c in clip_jobs):
            for c in clip_jobs:
                if c.kind == "idle":
                    c.role = "thinking"
                    break

        is_starter_1usd = (action_pack_size or "").lower().strip() == "starter_1usd"
        if topology.include_wait_listen and has_listen and not is_starter_1usd and not any(c.kind == "wait" for c in clip_jobs):
            clip_jobs.append(
                CompiledClipJob(
                    id="wait_listen",
                    kind="wait",
                    role="thinking",
                    tier="calm",
                    weight=50.0,
                    label_zh="凑近等待微动",
                    label_en="Lean-In Listening Micro-Motion",
                    start_anchor="F_listen",
                    end_anchor="F_listen",
                    duration_sec=4.5,
                    prompt=(
                        "Holding the closeup lean-in listening pose, blinks softly once, "
                        "gives a subtle attentive micro-nod while reading live chat, "
                        f"returning smoothly to the exact ending pose. {style.video_consistency_suffix}"
                    ),
                    muted=True,
                )
            )

        for dock in scenario.dock_transitions:
            if is_starter_1usd and (dock.from_anchor != "F_home" or dock.to_anchor != "F_listen"):
                continue
            if dock.from_anchor in compiled_anchor_ids and dock.to_anchor in compiled_anchor_ids:
                if not any(c.start_anchor == dock.from_anchor and c.end_anchor == dock.to_anchor and c.kind == "dock" for c in clip_jobs):
                    clip_jobs.append(
                        CompiledClipJob(
                            id=dock.id,
                            kind="dock",
                            role="transition",
                            tier="calm",
                            weight=60.0,
                            label_zh=dock.label_zh,
                            label_en=dock.label_en,
                            start_anchor=dock.from_anchor,
                            end_anchor=dock.to_anchor,
                            duration_sec=5.0 if is_starter_1usd else dock.duration_sec,
                            prompt=f"{dock.motion_prompt} {style.video_consistency_suffix}",
                            muted=True,
                        )
                    )

        live_reply_prompt = f"{scenario.live_reply_prompt_template} {style.video_consistency_suffix}"
        cost_estimate = self.estimate_cost(anchor_jobs, clip_jobs, framing)

        return CompiledBlueprint(
            preset_id=preset.id if preset else None,
            pack_id=resolved_pack_id,
            subject_prompt=subject,
            scenario=scenario,
            style=style,
            framing=framing,
            topology=topology,
            persona=persona,
            skin=skin,
            anchors=anchor_jobs,
            clips=clip_jobs,
            live_reply_video_prompt=live_reply_prompt,
            cost_estimate=cost_estimate,
        )


@lru_cache(maxsize=1)
def get_registry() -> TemplateRegistry:
    return TemplateRegistry()
