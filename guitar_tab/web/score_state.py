"""Helpers for loading and restoring the signed score editing state."""
from __future__ import annotations

from itsdangerous import BadData

from ..score.chord_progression import ChordProgression
from ..output import export_settings
from ..score.melody import MelodySelection


STATE_MAX_AGE = 8 * 60 * 60
STATE_REPLACE_MODES = {"musicxml", "project_open"}


def build(selection, filename, *, filters=None, progression=None, estimate_state=None,
          notation=None, fingering=None, tab_editor=None, tab_document=None,
          arrangement=None, project=None, output_settings=None, command_history=None):
    """Build the common serialized state used by score editing pages."""
    return {
        "selection": selection.to_data(),
        "filename": filename,
        "filters": filters or {},
        "progression": progression.to_data() if progression is not None else None,
        "estimate_state": estimate_state,
        "notation": notation or {},
        "fingering": fingering,
        "tab_editor": tab_editor,
        "tab_document": tab_document,
        "arrangement": arrangement,
        "project": project,
        "export_settings": export_settings.normalize(output_settings),
        "command_history": command_history,
    }


def decode(serializer, token, mode):
    """Decode a score token, allowing replacement flows to ignore stale state."""
    if not token:
        return None
    try:
        return serializer.loads(token, max_age=STATE_MAX_AGE)
    except BadData as exc:
        if mode in STATE_REPLACE_MODES:
            return None
        raise ValueError("作業情報が無効または期限切れです。楽譜を再度読み込んでください。") from exc


def restore(state):
    """Convert serialized score state into the domain objects used by the page."""
    return {
        "selection": MelodySelection.from_data(state["selection"]),
        "filename": state["filename"],
        "filters": state["filters"],
        "progression": (ChordProgression.from_data(state["progression"])
                        if state.get("progression") is not None else None),
        "estimate_state": state.get("estimate_state"),
        "notation": state.get("notation", {}),
        "fingering_state": state.get("fingering"),
        "tab_state": state.get("tab_editor"),
        "tab_document_data": state.get("tab_document"),
        "arrangement_state": state.get("arrangement"),
        "project_state": state.get("project"),
        "output_settings": state.get("export_settings"),
        "command_history": state.get("command_history"),
    }
