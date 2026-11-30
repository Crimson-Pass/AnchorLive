"""Pack factory: blueprint compilation execution, Fablun H3 Swap, QA, and offline demos."""

from .builder import BuildResult, PackBuilder, PackSwapper
from .demo_generator import ensure_default_demos, generate_demo_pack
from .qa import ClipQAResult, PackQAReport, audit_pack, compute_frame_mad, extract_frame, ffprobe_media, has_audio_stream, normalize_clip

__all__ = [
    "BuildResult",
    "ClipQAResult",
    "PackBuilder",
    "PackQAReport",
    "PackSwapper",
    "audit_pack",
    "compute_frame_mad",
    "ensure_default_demos",
    "extract_frame",
    "ffprobe_media",
    "generate_demo_pack",
    "has_audio_stream",
    "normalize_clip",
]
