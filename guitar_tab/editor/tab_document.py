"""Editable, server-validated guitar TAB documents.

The PDF pipeline intentionally returns a presentation-oriented dictionary.  This
module is the small, durable boundary used by the dedicated TAB editor instead:
the source note remains identifiable while the editable string, fret and timing
are kept in one exact (Fraction-backed) representation.
"""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
from functools import lru_cache
from math import lcm
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeElementTree
from defusedxml.common import DefusedXmlException
from music21.pitch import Pitch

from ..guitar.fingering import TUNING

VERSION = 1
MAX_EVENTS = 10000
MAX_FRET = 24
DEFAULT_BPM = 100
MIN_BPM = 30
MAX_BPM = 300
KEY_LABELS = {
    -7: "C♭", -6: "G♭", -5: "D♭", -4: "A♭", -3: "E♭", -2: "B♭", -1: "F",
    0: "C", 1: "G", 2: "D", 3: "A", 4: "E", 5: "B", 6: "F♯", 7: "C♯",
}
ROLES = {"melody", "bass", "inner", "accompaniment"}
TIE_VALUES = {None, "start", "stop", "continue"}
EVENT_FIELDS = (
    "event_id", "source_note_id", "role", "start", "duration", "pitch", "source_pitch",
    "string", "fret", "tie", "dots", "rest",
)


def _fail(path, reason="値・形式が不正です"):
    raise ValueError(f"TAB編集データの{path}：{reason}。")


def _fraction(value, path):
    if type(value) is not str:
        _fail(path, "整数または分数を文字列で指定してください")
    try:
        result = Fraction(value)
    except (ValueError, ZeroDivisionError):
        _fail(path, "分数が不正です")
    if result < 0 or result > 1000000:
        _fail(path, "数値が大きすぎます")
    return result


def _pitch_midi(value, path="音高"):
    if type(value) is not str or len(value) > 16:
        _fail(path, "音高が不正です")
    try:
        pitch = Pitch(value.replace("b", "-"))
        midi = Fraction(str(pitch.ps))
    except Exception as exc:
        raise ValueError(f"TAB編集データの{path}：音高が不正です。") from exc
    if midi.denominator != 1:
        _fail(path, "微分音は未対応です")
    return int(midi)


def _int(value, path, low, high):
    if type(value) is not int or not low <= value <= high:
        _fail(path, f"{low}〜{high}の整数が必要です")
    return value


def _end(document):
    return Fraction(document["end"])


def _measure_for(measures, start):
    for measure in measures:
        left = Fraction(measure["start"])
        if left <= start < left + Fraction(measure["duration"]):
            return measure["number"]
    return ""


def normalize(document):
    """Return a copy with defaults filled in, without accepting unsafe values."""
    if type(document) is not dict:
        _fail("全体")
    value = deepcopy(document)
    value.setdefault("version", VERSION)
    value.setdefault("end", "0")
    value.setdefault("capo", 0)
    value.setdefault("bpm", DEFAULT_BPM)
    value.setdefault("measures", [])
    events = value.setdefault("events", [])
    for event in events:
        event.setdefault("source_note_id", None)
        event.setdefault("role", "melody")
        event.setdefault("source_pitch", event.get("pitch"))
        event.setdefault("tie", None)
        event.setdefault("dots", 0)
        event.setdefault("rest", False)
    return value


def validate(document, *, end=None):
    document = normalize(document)
    if set(document) != {"version", "end", "capo", "bpm", "measures", "events"}:
        _fail("全体", "未対応の項目があります")
    _int(document["version"], "形式バージョン", VERSION, VERSION)
    _int(document["capo"], "カポ", 0, 12)
    _int(document["bpm"], "BPM", MIN_BPM, MAX_BPM)
    document_end = _fraction(document["end"], "曲の終端")
    if document_end <= 0 or (end is not None and document_end != Fraction(end)):
        _fail("曲の終端", "曲の範囲が不正です")
    measures = document["measures"]
    if type(measures) is not list or len(measures) > 2000:
        _fail("小節", "2000件以下の配列が必要です")
    previous = Fraction(0)
    for measure in measures:
        if type(measure) is not dict or set(measure) != {"number", "start", "duration"}:
            _fail("小節", "項目が不正です")
        if type(measure["number"]) is not str or len(measure["number"]) > 64:
            _fail("小節番号")
        start = _fraction(measure["start"], "小節の開始位置")
        duration = _fraction(measure["duration"], "小節の長さ")
        if duration <= 0 or start != previous or start + duration > document_end:
            _fail("小節", "時間が連続していないか、曲の範囲外です")
        previous = start + duration
    if measures and previous != document_end:
        _fail("小節", "曲の終端まで連続していません")
    events = document["events"]
    if type(events) is not list or len(events) > MAX_EVENTS:
        _fail("音符", f"{MAX_EVENTS}件以下の配列が必要です")
    ids, occupied = set(), []
    for event in events:
        if type(event) is not dict or set(event) != set(EVENT_FIELDS):
            _fail("音符", "項目が不正です")
        event_id = event["event_id"]
        if type(event_id) is not str or not event_id or event_id in ids or len(event_id) > 200:
            _fail("音符ID", "空か重複しています")
        ids.add(event_id)
        source_id = event["source_note_id"]
        if source_id is not None and (type(source_id) is not str or len(source_id) > 200):
            _fail("元音符ID")
        if event["role"] not in ROLES:
            _fail("役割")
        start = _fraction(event["start"], "音符の開始位置")
        duration = _fraction(event["duration"], "音符の長さ")
        if duration <= 0 or start + duration > document_end:
            _fail("音符", "開始位置・長さが曲の範囲外です")
        if type(event["rest"]) is not bool:
            _fail("休符")
        _int(event["dots"], "付点", 0, 3)
        if event["tie"] not in TIE_VALUES:
            _fail("タイ")
        if event["rest"]:
            if (event["pitch"] is not None or event["source_pitch"] is not None
                    or event["string"] is not None or event["fret"] is not None):
                _fail("休符", "音高・弦・フレットは指定できません")
            continue
        midi = _pitch_midi(event["pitch"])
        _pitch_midi(event["source_pitch"], "元の音高")
        if (event["string"] is None) != (event["fret"] is None):
            _fail("運指", "弦とフレットは同時に指定してください")
        if event["string"] is not None:
            string = _int(event["string"], "弦番号", 1, 6)
            fret = _int(event["fret"], "フレット", 0, MAX_FRET)
            expected = TUNING[string] + fret + document["capo"]
            if expected != midi:
                _fail("音高", "弦・フレットと一致しません")
            occupied.append((string, start, start + duration, event_id))
    for index, (string, left, right, event_id) in enumerate(occupied):
        for other_string, other_left, other_right, other_id in occupied[index + 1:]:
            if string == other_string and left < other_right and other_left < right:
                _fail("音符の重なり", f"{event_id}と{other_id}が同じ弦で重なっています")
    return document


def from_pipeline(result, measures):
    """Convert ``solo_guitar_pipeline.build`` output to the durable editor model."""
    normalized_measures = [{"number": str(m["number"]), "start": str(m["start"]),
                            "duration": str(m["duration"])} for m in measures]
    end = max((Fraction(m["start"]) + Fraction(m["duration"]) for m in normalized_measures), default=Fraction(0))
    capo = int(result.get("settings", {}).get("capo", 0))
    events = []
    occupied = []
    pipeline_notes = sorted(
        result.get("fingering", {}).get("notes", result.get("notes", ())),
        key=lambda note: (Fraction(note["start"]), Fraction(note["duration"]), str(note.get("noteId", ""))),
    )
    for index, note in enumerate(pipeline_notes, 1):
        string, fret = note.get("string"), note.get("fret")
        start = Fraction(note["start"])
        finish = start + Fraction(note["duration"])

        # The arrangement optimizer keeps the best musical position, but a
        # generated inner voice can still overlap a sustained note on that
        # string.  Re-pick from the note's own valid candidates before exposing
        # the result to the stricter document validator.
        options = []
        if string is not None and fret is not None:
            options.append((string, fret))
        options.extend((candidate.get("string"), candidate.get("fret"))
                       for candidate in note.get("candidates", ())
                       if candidate.get("string") is not None and candidate.get("fret") is not None)
        chosen = None
        seen = set()
        for option in options:
            option = (int(option[0]), int(option[1]))
            if option in seen:
                continue
            seen.add(option)
            if not any(other_string == option[0] and start < other_finish and other_start < finish
                       for other_string, other_start, other_finish in occupied):
                chosen = option
                break
        if chosen is None:
            # Keep the source/timing information so the editor can repair it;
            # a missing position is represented as an unconverted TAB event.
            string, fret = None, None
        else:
            string, fret = chosen
            occupied.append((string, start, finish))
        event = {
            "event_id": f"event-{note.get('noteId') or index}",
            "source_note_id": None if note.get("generated") else note.get("noteId"),
            "role": note.get("role", "melody"),
            "start": str(note["start"]), "duration": str(note["duration"]),
            "pitch": note.get("pitch"), "source_pitch": note.get("sourcePitch", note.get("source_pitch", note.get("pitch"))),
            "string": string, "fret": fret,
            "tie": note.get("tie"), "dots": int(note.get("dots", 0) or 0),
            "rest": False,
        }
        events.append(event)
    document = {"version": VERSION, "end": str(end), "capo": capo, "bpm": DEFAULT_BPM,
                "measures": normalized_measures, "events": events}
    return validate(document)


def _event(document, event_id):
    return next((event for event in document["events"] if event["event_id"] == event_id), None)


def _new_id(document):
    used = {event["event_id"] for event in document["events"]}
    index = 1
    while f"event-new-{index}" in used:
        index += 1
    return f"event-new-{index}"


def _tie_neighbor(events, event, direction, *, piano=False):
    """Find the adjacent note for a TAB or piano tie."""
    start = Fraction(event["start"])
    finish = start + Fraction(event["duration"])
    candidates = [
        other for other in events
        if other is not event and not other["rest"]
        and ((other["source_pitch"] == event["source_pitch"] and piano)
             or (other["pitch"] == event["pitch"] and other["string"] == event["string"] and not piano))
        and (Fraction(other["start"]) == finish if direction == "next"
             else Fraction(other["start"]) + Fraction(other["duration"]) == start)
    ]
    return min(candidates, key=lambda item: (Fraction(item["start"]), item["event_id"]), default=None)


def apply_command(document, command):
    """Apply one editor command and validate the complete result atomically."""
    current = validate(document)
    if type(command) is not dict or type(command.get("type")) is not str:
        _fail("操作", "操作種別が必要です")
    action = command["type"]
    updated = deepcopy(current)
    event_id = command.get("event_id")
    event = _event(updated, event_id) if event_id is not None else None
    if action in {"set_fret", "set_string", "set_position", "set_start", "set_duration", "set_tie", "set_rest", "delete_event"} and event is None:
        _fail("操作", "対象音符が存在しません")
    if action == "set_bpm":
        updated["bpm"] = _int(command.get("bpm"), "BPM", MIN_BPM, MAX_BPM)
    elif action == "set_fret":
        if event["rest"] or event["string"] is None:
            _fail("フレット", "休符・未変換音には設定できません")
        event["fret"] = _int(command.get("fret"), "フレット", 0, MAX_FRET)
        event["pitch"] = _pitch_name(TUNING[event["string"]] + event["fret"] + updated["capo"])
    elif action == "set_string":
        if event["rest"] or event["fret"] is None:
            _fail("弦", "休符・未変換音には設定できません")
        event["string"] = _int(command.get("string"), "弦番号", 1, 6)
        event["pitch"] = _pitch_name(TUNING[event["string"]] + event["fret"] + updated["capo"])
    elif action == "set_position":
        if event["rest"]:
            _fail("運指", "休符には設定できません")
        string = _int(command.get("string"), "弦番号", 1, 6)
        fret = _int(command.get("fret"), "フレット", 0, MAX_FRET)
        event.update(string=string, fret=fret,
                     pitch=_pitch_name(TUNING[string] + fret + updated["capo"]))
    elif action == "set_start":
        event["start"] = str(_fraction(command.get("start"), "開始位置"))
    elif action == "set_duration":
        duration = _fraction(command.get("duration"), "音符の長さ")
        if duration <= 0:
            _fail("音符の長さ", "0より大きい値が必要です")
        event["duration"] = str(duration)
        event["dots"] = _int(command.get("dots", event["dots"]), "付点", 0, 3)
    elif action == "set_tie":
        tie = command.get("tie")
        if tie not in TIE_VALUES:
            _fail("タイ")
        if event["rest"]:
            _fail("タイ", "休符には設定できません")
        tie_staff = command.get("staff", "tab")
        if tie_staff not in {"tab", "piano"}:
            _fail("タイ", "対象譜面が不正です")
        piano_tie = tie_staff == "piano"
        if tie == "start":
            neighbor = _tie_neighbor(updated["events"], event, "next", piano=piano_tie)
            if neighbor is None:
                _fail("タイ", "次に続く同じ音高の音符がありません")
            event["tie"] = "start"
            neighbor["tie"] = "stop"
        elif tie == "stop":
            neighbor = _tie_neighbor(updated["events"], event, "previous", piano=piano_tie)
            if neighbor is None:
                _fail("タイ", "前から続く同じ音高の音符がありません")
            neighbor["tie"] = "start"
            event["tie"] = "stop"
        elif tie is None:
            previous = _tie_neighbor(updated["events"], event, "previous", piano=piano_tie)
            following = _tie_neighbor(updated["events"], event, "next", piano=piano_tie)
            old_tie = event["tie"]
            event["tie"] = None
            if old_tie == "start" and following is not None and following["tie"] == "stop":
                following["tie"] = None
            if old_tie == "stop" and previous is not None and previous["tie"] == "start":
                previous["tie"] = None
        else:
            event["tie"] = tie
    elif action == "set_rest":
        rest = command.get("rest")
        if type(rest) is not bool:
            _fail("休符", "真偽値が必要です")
        event["rest"] = rest
        if rest:
            event.update(pitch=None, source_pitch=None, string=None, fret=None, tie=None)
        else:
            string = _int(command.get("string", 1), "弦番号", 1, 6)
            fret = _int(command.get("fret", 0), "フレット", 0, MAX_FRET)
            pitch = _pitch_name(TUNING[string] + fret + updated["capo"])
            event.update(string=string, fret=fret, pitch=pitch, source_pitch=pitch)
    elif action == "delete_event":
        updated["events"].remove(event)
    elif action == "add_event":
        raw = command.get("event")
        if type(raw) is not dict:
            _fail("追加音符")
        new_event = {field: raw.get(field) for field in EVENT_FIELDS}
        new_event["event_id"] = raw.get("event_id") or _new_id(updated)
        new_event.setdefault("source_note_id", None)
        new_event.setdefault("role", "melody")
        new_event.setdefault("source_pitch", new_event.get("pitch"))
        new_event.setdefault("tie", None)
        new_event.setdefault("dots", 0)
        new_event.setdefault("rest", False)
        if not new_event["rest"]:
            string = _int(new_event.get("string"), "弦番号", 1, 6)
            fret = _int(new_event.get("fret"), "フレット", 0, MAX_FRET)
            new_event["pitch"] = _pitch_name(TUNING[string] + fret + updated["capo"])
            if not new_event["source_pitch"]:
                new_event["source_pitch"] = new_event["pitch"]
        updated["events"].append(new_event)
    else:
        _fail("操作", "未対応の操作です")
    return validate(updated)


def _pitch_name(midi):
    return Pitch(midi).nameWithOctave.replace("-", "b")


def playback_events(document):
    result = []
    for event in sorted(document["events"], key=lambda item: Fraction(item["start"])):
        if event["rest"] or event["pitch"] is None or event["string"] is None:
            continue
        result.append({"start": float(Fraction(event["start"])),
                       "end": float(Fraction(event["start"]) + Fraction(event["duration"])),
                       "midi": _pitch_midi(event["pitch"]), "channel": "melody",
                       "event_id": event["event_id"]})
    return result


def layout(document):
    """Build stable columns for the TAB-only HTML editor."""
    document = validate(document)
    result = []
    for measure in document["measures"]:
        left = Fraction(measure["start"])
        measure_duration = Fraction(measure["duration"])
        right = left + measure_duration
        events = [event for event in document["events"]
                  if left <= Fraction(event["start"]) < right]
        # Include the measure start even when the first note is later.  The
        # empty column preserves the rest before that note in the visual time
        # line shared with the piano staff.
        starts = sorted({left, *(Fraction(event["start"]) for event in events)})
        columns = []
        for index, start in enumerate(starts):
            next_start = starts[index + 1] if index + 1 < len(starts) else right
            columns.append({
                "start": str(start),
                "width_percent": float((next_start - start) / measure_duration * 100),
                "events": [event for event in events if Fraction(event["start"]) == start],
            })
        result.append({"number": measure["number"], "start": measure["start"],
                       "duration": measure["duration"], "columns": columns})
    return result


def key_label(fifths):
    """Return a compact major-key label for the score header."""
    try:
        fifths = int(fifths)
    except (TypeError, ValueError) as exc:
        raise ValueError("調号が不正です。") from exc
    if fifths not in KEY_LABELS:
        raise ValueError("調号は-7〜7の範囲で指定してください。")
    accidental_count = abs(fifths)
    suffix = "♯" if fifths > 0 else "♭" if fifths < 0 else ""
    return f"{KEY_LABELS[fifths]}（{accidental_count}{suffix}）"


def key_fifths_from_musicxml(data):
    """Read the first MusicXML key signature without accepting external entities."""
    try:
        root = SafeElementTree.fromstring(data)
    except (SafeElementTree.ParseError, DefusedXmlException, ValueError):
        return 0
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "key":
            continue
        for child in element:
            if child.tag.rsplit("}", 1)[-1] != "fifths":
                continue
            try:
                value = int(child.text)
            except (TypeError, ValueError):
                return 0
            return value if -7 <= value <= 7 else 0
    return 0


def to_musicxml(document, title="TAB編集", *, include_tab=True, key_fifths=0, piano=False):
    document = validate(document)
    if piano and include_tab:
        raise ValueError("ピアノ譜とTAB譜を同時に大譜表形式では出力できません。")
    _int(key_fifths, "調号", -7, 7)
    root = ET.Element("score-partwise", version="4.0")
    ET.SubElement(ET.SubElement(root, "work"), "work-title").text = title
    part_list = ET.SubElement(root, "part-list")
    score_part = ET.SubElement(part_list, "score-part", id="guitar")
    ET.SubElement(score_part, "part-name").text = "Guitar TAB"
    part = ET.SubElement(root, "part", id="guitar")
    for index, measure in enumerate(document["measures"]):
        target = ET.SubElement(part, "measure", number=measure["number"])
        left = Fraction(measure["start"])
        right = left + Fraction(measure["duration"])
        local = sorted((event for event in document["events"]
                        if left <= Fraction(event["start"]) < right),
                       key=lambda event: (Fraction(event["start"]), event["event_id"]))
        denominators = [Fraction(measure["duration"]).denominator]
        denominators.extend(Fraction(event["start"]) - left for event in local)
        denominators.extend(Fraction(event["duration"]) for event in local)
        denominators = [value.denominator for value in denominators]
        divisions = lcm(*(denominators or [1]))
        if index == 0:
            attrs = ET.SubElement(target, "attributes")
            ET.SubElement(attrs, "divisions").text = str(divisions)
            key = ET.SubElement(attrs, "key")
            ET.SubElement(key, "fifths").text = str(key_fifths)
            time = ET.SubElement(attrs, "time")
            ET.SubElement(time, "beats").text = "4"
            ET.SubElement(time, "beat-type").text = "4"
            clef = ET.SubElement(attrs, "clef", **({"number": "1"} if include_tab or piano else {}))
            ET.SubElement(clef, "sign").text = "G"
            ET.SubElement(clef, "line").text = "2"
            if piano:
                ET.SubElement(attrs, "staves").text = "2"
                bass_clef = ET.SubElement(attrs, "clef", number="2")
                ET.SubElement(bass_clef, "sign").text = "F"
                ET.SubElement(bass_clef, "line").text = "4"
            if include_tab:
                ET.SubElement(attrs, "staves").text = "2"
                tab_clef = ET.SubElement(attrs, "clef", number="2")
                ET.SubElement(tab_clef, "sign").text = "TAB"
                ET.SubElement(tab_clef, "line").text = "5"
                details = ET.SubElement(attrs, "staff-details", number="2")
                ET.SubElement(details, "staff-lines").text = "6"
                for line, string in enumerate(range(6, 0, -1), 1):
                    tuning = ET.SubElement(details, "staff-tuning", line=str(line))
                    name = _pitch_name(TUNING[string])
                    ET.SubElement(tuning, "tuning-step").text = name[0]
                    ET.SubElement(tuning, "tuning-octave").text = name[-1]
            direction = ET.SubElement(target, "direction")
            direction_type = ET.SubElement(direction, "direction-type")
            metronome = ET.SubElement(direction_type, "metronome")
            ET.SubElement(metronome, "beat-unit").text = "quarter"
            ET.SubElement(metronome, "per-minute").text = str(document["bpm"])
            ET.SubElement(direction, "sound", tempo=str(document["bpm"]))
        if piano:
            treble = [event for event in local if _piano_staff(event) == 1]
            bass = [event for event in local if _piano_staff(event) == 2]
            _append_staff(target, _staff_lanes(treble, left), left, right, divisions, staff=1, tab=False)
            backup = ET.SubElement(target, "backup")
            ET.SubElement(backup, "duration").text = str(int((right - left) * divisions))
            _append_staff(target, _staff_lanes(bass, left), left, right, divisions, staff=2, tab=False)
        else:
            lanes = _staff_lanes(local, left)
            _append_staff(target, lanes, left, right, divisions, staff=1, tab=False)
        if include_tab:
            backup = ET.SubElement(target, "backup")
            ET.SubElement(backup, "duration").text = str(int((right - left) * divisions))
            _append_staff(target, lanes, left, right, divisions, staff=2, tab=True)
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def _piano_staff(event):
    """Place bass-register and bass-role events on the lower piano staff."""
    if event.get("rest"):
        return 1
    if event.get("role") == "bass":
        return 2
    pitch = Pitch((event.get("source_pitch") or event["pitch"]).replace("b", "-"))
    return 2 if pitch.midi < 60 else 1


def _staff_lanes(local, left):
    """Partition overlapping onset groups into independent MusicXML voices."""
    groups = {}
    for event in local:
        groups.setdefault(Fraction(event["start"]), []).append(event)
    lanes = []
    for start in sorted(groups):
        same_start = sorted(groups[start], key=lambda item: (-Fraction(item["duration"]), item["event_id"]))
        # Chord notation requires equal-length notes in one onset group.  If
        # their lengths differ, use separate voices so each note can be split
        # into valid MusicXML values without moving the other note.
        grouped = [same_start] if len({Fraction(item["duration"]) for item in same_start}) == 1 else [[item] for item in same_start]
        for group in grouped:
            end = start + max(Fraction(item["duration"]) for item in group)
            lane = next((lane for lane in lanes if lane["end"] <= start), None)
            if lane is None:
                lane = {"end": left, "groups": []}
                lanes.append(lane)
            lane["groups"].append((start, group))
            lane["end"] = end
    return lanes or [{"end": left, "groups": []}]


def _append_staff(parent, lanes, left, right, divisions, *, staff, tab):
    """Append synchronized voices for one staff, preserving overlapping notes."""
    for voice, lane in enumerate(lanes, 1):
        if voice > 1:
            backup = ET.SubElement(parent, "backup")
            ET.SubElement(backup, "duration").text = str(int((right - left) * divisions))
        cursor = left
        for start, group in lane["groups"]:
            if start > cursor:
                _append_duration(parent, start - cursor, divisions, staff=staff, voice=voice, tab=tab)
            playable = [item for item in group if not item["rest"]]
            if playable:
                pieces = _duration_pieces(Fraction(playable[0]["duration"]))
                for piece_index, duration in enumerate(pieces):
                    for chord_index, item in enumerate(playable):
                        tie = None
                        if len(pieces) > 1:
                            tie = "start" if piece_index == 0 else "stop" if piece_index == len(pieces) - 1 else "continue"
                        item_for_piece = {**item, "tie": tie} if tie else item
                        _append_note(parent, item_for_piece, duration, divisions,
                                     chord_index > 0, staff=staff, voice=voice, tab=tab)
            else:
                _append_duration(parent, max(Fraction(item["duration"]) for item in group),
                                 divisions, staff=staff, voice=voice, tab=tab)
            cursor = max(cursor, start + max(Fraction(item["duration"]) for item in group))
        if cursor < right:
            _append_duration(parent, right - cursor, divisions, staff=staff, voice=voice, tab=tab)


def from_musicxml(data):
    """Import this editor's own two-staff MusicXML representation.

    The normal score importer intentionally validates ordinary MusicXML chord
    voices strictly.  TAB exports contain a standard staff and a synchronized
    TAB staff, so they need this small, explicit round-trip path instead of
    being treated as an arbitrary piano score.

    ``None`` means the XML is a regular MusicXML document and should be passed
    to the normal score importer.
    """
    if len(data) > 2 * 1024 * 1024:
        raise ValueError("ファイルは2 MiB以下にしてください。")
    try:
        root = SafeElementTree.fromstring(data)
    except (SafeElementTree.ParseError, DefusedXmlException, ValueError):
        return None
    for element in root.iter():
        if element.tag.startswith("{"):
            element.tag = element.tag.split("}", 1)[1]

    score_part = root.find("part-list/score-part")
    attributes = root.find("part/measure/attributes")
    clefs = attributes.findall("clef") if attributes is not None else []
    is_generated = (
        root.tag == "score-partwise"
        and score_part is not None
        and score_part.findtext("part-name") == "Guitar TAB"
        and root.find("part") is not None
        and len(root.findall("part")) == 1
        and attributes is not None
        and attributes.findtext("staves") == "2"
        and any(clef.findtext("sign") == "TAB" and clef.get("number") == "2" for clef in clefs)
    )
    if not is_generated:
        return None

    part = root.find("part")
    measures = part.findall("measure")
    if not measures:
        raise ValueError("TAB用MusicXMLに小節がありません。")
    divisions = None
    bpm = DEFAULT_BPM
    streams = []
    capo_candidates = []
    for measure in measures:
        number = measure.get("number")
        if not number:
            raise ValueError("TAB用MusicXMLの小節番号がありません。")
        by_staff = {1: [], 2: []}
        cursors = {}
        previous = {}
        extents = {1: Fraction(0), 2: Fraction(0)}
        for element in measure:
            if element.tag == "attributes":
                value = element.findtext("divisions")
                if value:
                    try:
                        divisions = Fraction(value)
                    except (ValueError, ZeroDivisionError) as exc:
                        raise ValueError("TAB用MusicXMLのdivisionsが不正です。") from exc
                    if divisions <= 0:
                        raise ValueError("TAB用MusicXMLのdivisionsは0より大きい値が必要です。")
                continue
            elif element.tag == "direction":
                value = element.findtext("direction-type/metronome/per-minute")
                if value:
                    try:
                        bpm = int(value)
                    except ValueError as exc:
                        raise ValueError("TAB用MusicXMLのBPMが不正です。") from exc
                continue
            elif element.tag != "note":
                continue
            if divisions is None:
                raise ValueError("TAB用MusicXMLの音の時間単位がありません。")
            try:
                staff = int(element.findtext("staff", "1"))
                voice = int(element.findtext("voice", "1"))
                duration = Fraction(element.findtext("duration")) / divisions
            except (TypeError, ValueError, ZeroDivisionError) as exc:
                raise ValueError("TAB用MusicXMLの音符の長さが不正です。") from exc
            if staff not in by_staff or duration <= 0:
                raise ValueError("TAB用MusicXMLの声部が不正です。")
            stream = (staff, voice)
            cursors.setdefault(stream, Fraction(0))
            previous.setdefault(stream, None)
            is_rest = element.find("rest") is not None
            is_chord = element.find("chord") is not None
            if is_chord:
                if previous[stream] is None or is_rest:
                    raise ValueError("TAB用MusicXMLの和音の先頭となる音符がありません。")
                onset = previous[stream][0]
            else:
                onset = cursors[stream]
                cursors[stream] += duration
                previous[stream] = None if is_rest else (onset, duration)
            extents[staff] = max(extents[staff], onset + duration)
            pitch = None
            if not is_rest:
                step = (element.findtext("pitch/step") or "").strip()
                octave = (element.findtext("pitch/octave") or "").strip()
                alter_text = (element.findtext("pitch/alter") or "0").strip()
                try:
                    alter = int(alter_text)
                    if alter < -2 or alter > 2:
                        raise ValueError
                    pitch = _pitch_name(int(Pitch(f"{step}{'#' * alter if alter > 0 else 'b' * -alter}{octave}").midi))
                except (ValueError, TypeError, AttributeError) as exc:
                    raise ValueError("TAB用MusicXMLの音高が不正です。") from exc
            technical_string = element.findtext("notations/technical/string")
            technical_fret = element.findtext("notations/technical/fret")
            string = fret = None
            if technical_string is not None or technical_fret is not None:
                try:
                    string, fret = int(technical_string), int(technical_fret)
                except (TypeError, ValueError) as exc:
                    raise ValueError("TAB用MusicXMLの弦・フレットが不正です。") from exc
                if not 1 <= string <= 6 or not 0 <= fret <= MAX_FRET:
                    raise ValueError("TAB用MusicXMLの弦・フレットが不正です。")
                if pitch is not None:
                    capo_candidates.append(_pitch_midi(pitch) - TUNING[string] - fret)
            tie = element.find("notations/tied")
            tie = tie.get("type") if tie is not None else None
            if tie not in TIE_VALUES:
                tie = None
            by_staff[staff].append({
                "onset": onset, "duration": duration, "rest": is_rest,
                "pitch": pitch, "string": string, "fret": fret,
                "tie": tie, "dots": len(element.findall("dot")),
            })
        if not by_staff[1] or not by_staff[2]:
            raise ValueError("TAB用MusicXMLの五線譜とTAB譜を読み取れません。")
        standard, tab = by_staff[1], by_staff[2]
        if len(standard) != len(tab) or any(
            left["onset"] != right["onset"] for left, right in zip(standard, tab)
        ):
            raise ValueError("TAB用MusicXMLの五線譜とTAB譜の位置が一致しません。")
        # Older versions emitted a chord group once for every note in that
        # group.  Collapse only exact repeated groups from this
        # app-owned format; ordinary MusicXML remains strictly validated by
        # the regular importer.
        paired = []
        for standard_note, tab_note in zip(standard, tab):
            fingerprint = (
                standard_note["onset"], standard_note["duration"], standard_note["rest"],
                standard_note["pitch"], tab_note["string"], tab_note["fret"],
                tab_note["tie"], tab_note["dots"],
            )
            paired.append((standard_note, tab_note, fingerprint))
        # Voices are serialized one after another, so their XML order is not
        # chronological.  Re-sort the paired streams before rebuilding the
        # editor timeline; otherwise a fill rest from voice 1 can appear
        # before a real note from voice 2 at the same onset.
        paired.sort(key=lambda item: (item[0]["onset"], item[0]["rest"], -item[0]["duration"]))
        collapsed = []
        cursor = 0
        while cursor < len(paired):
            end = cursor + 1
            while end < len(paired) and paired[end][0]["onset"] == paired[cursor][0]["onset"]:
                end += 1
            group = paired[cursor:end]
            half = len(group) // 2
            if half and len(group) % 2 == 0 and group[:half] == group[half:]:
                group = group[:half]
            collapsed.extend(group)
            cursor = end
        standard = [item[0] for item in collapsed]
        tab = [item[1] for item in collapsed]
        streams.append((number, max(extents.values()), standard, tab))

    if not 30 <= bpm <= 300:
        raise ValueError("TAB用MusicXMLのBPMは30〜300で指定してください。")
    capo = 0
    if capo_candidates:
        if len(set(capo_candidates)) != 1 or not 0 <= capo_candidates[0] <= 12:
            raise ValueError("TAB用MusicXMLのカポ情報が不正です。")
        capo = capo_candidates[0]
    start = Fraction(0)
    events = []
    normalized_measures = []
    for number, duration, standard, tab in streams:
        normalized_measures.append({"number": number, "start": str(start), "duration": str(duration)})
        for index, (note, tab_note) in enumerate(zip(standard, tab), 1):
            if note["rest"]:
                event = {"pitch": None, "source_pitch": None, "string": None, "fret": None, "rest": True}
            else:
                tab_pitch = tab_note["pitch"] if tab_note["string"] is not None else note["pitch"]
                event = {
                    "pitch": tab_pitch, "source_pitch": note["pitch"], "string": tab_note["string"],
                    "fret": tab_note["fret"], "rest": False,
                }
            events.append({
                "event_id": f"event-{len(events) + 1}", "source_note_id": None,
                "role": "melody", "start": str(start + note["onset"]),
                "duration": str(note["duration"]), **event,
                "tie": tab_note["tie"], "dots": note["dots"],
            })
        start += duration
    document = {"version": VERSION, "end": str(start), "capo": capo, "bpm": bpm,
                "measures": normalized_measures, "events": events}
    try:
        return validate(document)
    except ValueError as exc:
        raise ValueError(f"TAB用MusicXMLをTAB編集データへ変換できません：{exc}") from exc


_DURATION_CANDIDATES = tuple(sorted({
    Fraction(4), Fraction(2), Fraction(1), Fraction(1, 2), Fraction(1, 4), Fraction(1, 8), Fraction(1, 16), Fraction(1, 32),
    *(base * (2 - Fraction(1, 2 ** dots))
      for dots in range(1, 4)
      for base in (Fraction(4), Fraction(2), Fraction(1), Fraction(1, 2), Fraction(1, 4), Fraction(1, 8))),
    *(base * Fraction(2, 3)
      for base in (Fraction(4), Fraction(2), Fraction(1), Fraction(1, 2), Fraction(1, 4), Fraction(1, 8))),
}, reverse=True))


@lru_cache(maxsize=None)
def _decompose_short_duration(duration):
    if duration == 0:
        return ()
    for piece in _DURATION_CANDIDATES:
        if piece > duration or piece == 4:
            continue
        remainder = _decompose_short_duration(duration - piece)
        if remainder is not None:
            return (piece, *remainder)
    return None


def _duration_pieces(duration):
    """Split an exact duration into MusicXML-representable note values."""
    duration = Fraction(duration)
    if duration <= 0:
        raise ValueError(f"音価{duration}はMusicXMLへ出力できません。")
    whole_count = int(duration // 4)
    remainder = duration - 4 * whole_count
    pieces = _decompose_short_duration(remainder)
    if pieces is None:
        raise ValueError(f"音価{duration}はMusicXMLへ出力できません。")
    return (4,) * whole_count + pieces


def _append_duration(parent, duration, divisions, *, staff=1, voice=1, tab=False):
    for piece in _duration_pieces(duration):
        _append_note(parent, None, piece, divisions, staff=staff, voice=voice, tab=tab)


def _append_note(parent, event, duration, divisions, chord=False, *, staff=1, voice=1, tab=False):
    note = ET.SubElement(parent, "note")
    if chord:
        ET.SubElement(note, "chord")
    if event is None or event["rest"] or (tab and event["string"] is None):
        ET.SubElement(note, "rest")
    else:
        pitch_value = event["pitch"] if tab else (event.get("source_pitch") or event["pitch"])
        pitch = Pitch(pitch_value.replace("b", "-"))
        node = ET.SubElement(note, "pitch")
        ET.SubElement(node, "step").text = pitch.step
        if pitch.accidental is not None:
            ET.SubElement(node, "alter").text = str(int(pitch.accidental.alter))
        ET.SubElement(node, "octave").text = str(pitch.octave)
    ET.SubElement(note, "duration").text = str(int(duration * divisions))
    ET.SubElement(note, "voice").text = str(voice)
    kind, dots, tuplet = _duration_type(duration)
    ET.SubElement(note, "type").text = kind
    for _ in range(dots):
        ET.SubElement(note, "dot")
    if tuplet:
        modification = ET.SubElement(note, "time-modification")
        ET.SubElement(modification, "actual-notes").text = "3"
        ET.SubElement(modification, "normal-notes").text = "2"
    ET.SubElement(note, "staff").text = str(staff)
    notations = None
    if event is not None and not event["rest"] and event["tie"] is not None:
        ET.SubElement(note, "tie", type=event["tie"])
        notations = ET.SubElement(note, "notations")
        ET.SubElement(notations, "tied", type=event["tie"])
    if event is not None and not event["rest"] and tab and event["string"] is not None:
        if notations is None:
            notations = ET.SubElement(note, "notations")
        technical = ET.SubElement(notations, "technical")
        ET.SubElement(technical, "string").text = str(event["string"])
        ET.SubElement(technical, "fret").text = str(event["fret"])


def _duration_type(duration):
    mapping = {Fraction(4): "whole", Fraction(2): "half", Fraction(1): "quarter",
               Fraction(1, 2): "eighth", Fraction(1, 4): "16th", Fraction(1, 8): "32nd",
               Fraction(1, 16): "64th", Fraction(1, 32): "128th"}
    if duration in mapping:
        return mapping[duration], 0, False
    for dots in range(1, 4):
        factor = 2 - Fraction(1, 2 ** dots)
        for base, name in ((Fraction(4), "whole"), (Fraction(2), "half"), (Fraction(1), "quarter"),
                           (Fraction(1, 2), "eighth"), (Fraction(1, 4), "16th"), (Fraction(1, 8), "32nd")):
            if duration == base * factor:
                return name, dots, False
    for base, name in ((Fraction(4), "whole"), (Fraction(2), "half"), (Fraction(1), "quarter"),
                       (Fraction(1, 2), "eighth"), (Fraction(1, 4), "16th"), (Fraction(1, 8), "32nd")):
        triplet = base * Fraction(2, 3)
        if duration == triplet:
            return name, 0, True
    raise ValueError(f"音価{duration}はMusicXMLへ出力できません。")
