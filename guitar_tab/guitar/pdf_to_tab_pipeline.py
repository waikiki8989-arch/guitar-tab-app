"""Compatibility entry point for the unified PDF-to-TAB pipeline.

PDF and MusicXML inputs now share ``solo_guitar_pipeline.build``. This module
keeps the historical import path used by callers and tests.
"""
from __future__ import annotations

from .capo_optimization import capo_from_key
from .solo_guitar_pipeline import SoloGuitarPipelineError
from .solo_guitar_pipeline import build as _build_solo_guitar


def build(notes, *, hand="both", mode="melody", max_voices=3, max_fret=20,
          fingering_mode="standard", capo=None, key_fifths=None, key_mode="major", chords=()):
    """Build a TAB using the shared MusicXML/PDF conversion pipeline."""
    if mode not in ("auto", "solo", "chord", "melody", "bass", "single"):
        raise SoloGuitarPipelineError("演奏モードが不正です。")
    shared_capo = capo
    if shared_capo is None and mode in ("melody", "bass", "single") and key_fifths is not None:
        shared_capo = capo_from_key(key_fifths)
    effective_mode = "solo" if mode == "melody" and chords else mode
    return _build_solo_guitar(
        notes,
        hand=hand,
        mode=effective_mode,
        max_voices=max_voices,
        max_fret=max_fret,
        fingering_mode=fingering_mode,
        capo=shared_capo,
        key_fifths=key_fifths or 0,
        key_mode=key_mode,
        chords=chords,
    )


__all__ = ["build"]
