"""Pydantic v2 schemas for AnchorLive's 6-dimension template system and compiled anchor graphs."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, model_validator


class AnchorDef(BaseModel):
    id: str  # e.g. F_home, F_listen, F_action
    label_zh: str
    label_en: str
    pose_prompt: str
    camera_distance: str = "medium_closeup"
    derive_from: str = ""  # Empty for root F_home; e.g. F_home for edited/derived F_listen


class IdleActionDef(BaseModel):
    id: str
    label_zh: str
    label_en: str
    role: Literal["idle", "thinking"] = "idle"
    duration_sec: float = 5.0
    motion_prompt: str


class DockTransitionDef(BaseModel):
    id: str
    from_anchor: str
    to_anchor: str
    label_zh: str
    label_en: str
    duration_sec: float = 3.0
    motion_prompt: str


class InstantClipDef(BaseModel):
    id: str
    intent: str  # e.g. hello, gift, price_cta, song_request, hype_gg, goodnight
    label_zh: str
    label_en: str
    event: Literal["chat", "gift", "follow", "cta"] = "chat"
    start_anchor: str = "F_home"
    end_anchor: str = "F_home"
    duration_sec: float = 5.0
    motion_prompt: str
    default_line_zh: str
    default_line_en: str


class ScenarioSpec(BaseModel):
    id: str
    name_zh: str
    name_en: str
    category: str
    description_zh: str
    description_en: str
    default_subject_zh: str
    default_subject_en: str
    anchors: list[AnchorDef]
    idle_actions: list[IdleActionDef]
    dock_transitions: list[DockTransitionDef]
    instant_clips: list[InstantClipDef]
    live_reply_prompt_template: str
    recommended_pacing: dict[str, float] = Field(
        default_factory=lambda: {"idle_sec": 5.0, "dock_sec": 3.0, "reply_sec": 5.0}
    )


class StyleSpec(BaseModel):
    id: str
    name_zh: str
    name_en: str
    description_zh: str
    description_en: str
    image_positive: str
    image_negative: str
    video_consistency_suffix: str
    lighting: str
    recommended_image_model: str = "flux-3"


class FramingSpec(BaseModel):
    id: str
    name_zh: str
    name_en: str
    ratio: Literal["9:16", "16:9", "1:1"]
    width: int
    height: int
    h3_resolution: str = "720p"
    image_size_hint: str = "2k"
    composition_prompt: str
    green_screen: bool = False
    safe_zone_notes: str = ""


class TopologySpec(BaseModel):
    id: Literal["lite_star", "standard_dual", "pro_tri_anchor"]
    name_zh: str
    name_en: str
    description_zh: str
    description_en: str
    anchor_count: int
    idle_count: int
    include_wait_listen: bool
    include_action_anchor: bool
    instant_count: int
    estimated_clip_count: int


class IntentRuleDef(BaseModel):
    intent: str
    pattern: str
    priority: int = 80


class VoicePresetDef(BaseModel):
    edge_tts: str = "zh-CN-XiaoxiaoNeural"
    indextts2_hint: str = ""
    elevenlabs_voice_id: str = ""
    openai_voice: str = "nova"
    gemini_voice: str = "Aoede"


class PersonaSpec(BaseModel):
    id: str
    name_zh: str
    name_en: str
    scenario_id: str
    language: Literal["zh", "en", "bilingual"] = "zh"
    tagline_zh: str
    tagline_en: str
    system_prompt: str
    max_chars: int = 18
    reply_duration_sec: float = 4.2
    warmup_topics: list[str]
    blocked_patterns: list[str] = Field(default_factory=list)
    troll_reply: str = "谢谢宝子捧场啦，咱们聊点开心的～"
    intent_rules: list[IntentRuleDef] = Field(default_factory=list)
    voice_presets: VoicePresetDef = Field(default_factory=VoicePresetDef)


class SkinSpec(BaseModel):
    id: str
    name_zh: str
    name_en: str
    description_zh: str
    description_en: str
    layout_mode: Literal["phone_vertical", "landscape", "widget_square", "obs_bare"]
    show_chat_overlay: bool = True
    show_gift_bar: bool = True
    show_product_card: bool = False
    show_subtitles: bool = True


class PresetBundle(BaseModel):
    id: str
    name_zh: str
    name_en: str
    badge: str = ""
    description_zh: str
    description_en: str
    scenario: str
    style: str
    framing: str
    topology: Literal["lite_star", "standard_dual", "pro_tri_anchor"]
    persona: str
    skin: str
    subject_prompt: str
    tags: list[str] = Field(default_factory=list)


class ActionSpec(BaseModel):
    id: str
    category: str
    name_zh: str
    name_en: str
    kind: Literal["idle", "wait", "dock", "instant"] = "idle"
    role: Literal["idle", "thinking", "transition", "instant"] = "idle"
    tier: Literal["calm", "medium", "rare"] = "medium"
    weight: float = 25.0
    cooldown_sec: float = 0.0
    duration_sec: float = 5.0
    start_anchor: str = "F_home"
    end_anchor: str = "F_home"
    compatible_scenarios: list[str] = Field(default_factory=lambda: ["*"])
    gift_tier: Literal["", "small", "medium", "mega"] = ""
    intent: str = ""
    event: str = ""
    motion_prompt: str
    default_line_zh: str = ""
    default_line_en: str = ""
    tags: list[str] = Field(default_factory=list)


class CompiledAnchorJob(BaseModel):
    id: str
    label_zh: str
    label_en: str
    derive_from: str = ""
    prompt: str
    negative_prompt: str
    width: int
    height: int
    ratio: str


class CompiledClipJob(BaseModel):
    id: str
    kind: Literal["idle", "wait", "dock", "instant"]
    role: str = "idle"
    tier: Literal["calm", "medium", "rare"] = "calm"
    weight: float = 25.0
    cooldown_sec: float = 0.0
    category: str = ""
    gift_tier: str = ""
    intent: str = ""
    event: str = ""
    pattern: str = ""
    label_zh: str
    label_en: str
    start_anchor: str
    end_anchor: str
    duration_sec: float
    prompt: str
    speech_text: str = ""
    muted: bool = True


class CostLineItem(BaseModel):
    provider_label: str
    image_cost_usd: float
    video_cost_usd: float
    total_build_usd: float
    per_live_reply_usd: float
    hourly_idle_usd: float = 0.0
    notes: str = ""


class CostEstimate(BaseModel):
    clip_count: int
    total_video_sec: float
    anchor_count: int
    estimates: list[CostLineItem]


class CompiledBlueprint(BaseModel):
    preset_id: str | None = None
    pack_id: str
    subject_prompt: str
    scenario: ScenarioSpec
    style: StyleSpec
    framing: FramingSpec
    topology: TopologySpec
    persona: PersonaSpec
    skin: SkinSpec
    anchors: list[CompiledAnchorJob]
    clips: list[CompiledClipJob]
    live_reply_video_prompt: str
    cost_estimate: CostEstimate

    @model_validator(mode="after")
    def _validate_graph_invariants(self) -> "CompiledBlueprint":
        anchor_ids = {a.id for a in self.anchors}
        if "F_home" not in anchor_ids:
            raise ValueError("Blueprint must include root anchor F_home.")
        for clip in self.clips:
            if clip.start_anchor not in anchor_ids:
                raise ValueError(f"Clip {clip.id} references unknown start_anchor {clip.start_anchor}")
            if clip.end_anchor not in anchor_ids:
                raise ValueError(f"Clip {clip.id} references unknown end_anchor {clip.end_anchor}")
        return self


# --- Runtime Pack Manifest (matches zero-seam player contract) ---

class AnchorSpec(BaseModel):
    id: str
    image_url: str
    width: int
    height: int


class IdleNodeEntry(BaseModel):
    id: str
    label: str
    role: Literal["idle", "thinking"] = "idle"
    tier: Literal["calm", "medium", "rare"] = "calm"
    weight: float = 25.0
    cooldown_sec: float = 0.0
    clip_url: str
    start_anchor: str = "F_home"
    end_anchor: str = "F_home"
    duration_sec: float


class DockEdgeEntry(BaseModel):
    id: str
    from_anchor: str
    to_anchor: str
    clip_url: str
    duration_sec: float


class InstantClipSpec(BaseModel):
    id: str
    event: str = "chat"
    intent: str
    gift_tier: str = ""
    pattern: str = ""
    text: str
    clip_url: str
    start_anchor: str = "F_home"
    end_anchor: str = "F_home"
    duration_sec: float


class MotionClipEntry(BaseModel):
    id: str
    kind: str
    clip_url: str
    start_anchor: str
    end_anchor: str
    duration_sec: float
    muted: bool = True


class AnchorGraphManifest(BaseModel):
    version: str = "1.0.0"
    pack_id: str
    title: str
    scenario_id: str
    style_id: str
    framing_id: str
    topology_id: str
    persona_id: str
    skin_id: str
    ratio: str = "9:16"
    width: int = 540
    height: int = 960
    is_demo: bool = False
    render_engine: str = ""
    primary_anchor: str = "F_home"
    listen_anchor: str = "F_listen"
    anchors: dict[str, AnchorSpec]
    idle_nodes: list[IdleNodeEntry]
    dock_transitions: list[DockEdgeEntry] = Field(default_factory=list)
    wait_listen: MotionClipEntry | None = None
    instant_clips: list[InstantClipSpec] = Field(default_factory=list)
    demo_live_replies: list[dict[str, str]] = Field(default_factory=list)
    qa_passed: bool = False
    qa_max_mad: float = 0.0
