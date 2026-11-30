from pathlib import Path
from io import BytesIO
import os
import secrets

from flask import Flask, redirect, render_template, request, send_file, jsonify, url_for
from itsdangerous import BadData, URLSafeTimedSerializer

from guitar_tab.score.chord_progression import ChordProgression, KIND_LABELS, SOURCE_LABELS
from guitar_tab.score.chord_estimation import DEFAULT_SETTINGS, estimate_sections
from guitar_tab.score.melody import FILTER_FIELDS, MelodySelection, filter_notes, filter_options
from guitar_tab.score.musicxml_parser import MAX_XML_BYTES, parse_score
from guitar_tab.score.score_preview import build_preview
from guitar_tab.guitar.fingering import reconcile, apply_action
from guitar_tab.editor.tab_score import editor_state, edit, build_tab_preview
from guitar_tab.editor import score_commands
import guitar_tab.guitar.arrangement as arrangement
from guitar_tab.guitar.arrangement_score import build_arrangement_preview
import guitar_tab.output.project as project
import guitar_tab.output.export_settings as export_settings
import guitar_tab.output.score_export as score_export
import guitar_tab.editor.tab_document as tab_document
import guitar_tab.input.pdf_preview as pdf_preview
# Kept as a module-level compatibility alias for integrations and tests that patch app.omr.
import omr
from guitar_tab.guitar.pdf_to_tab_pipeline import build as build_pdf_tab
from guitar_tab.input.pdf_recognition import key_fifths, recognition_data, recognize_page
from guitar_tab.web.score_state import (STATE_MAX_AGE, build as build_score_state,
                                        decode as decode_score_state, restore as restore_score_state)
from guitar_tab.guitar.solo_guitar_pipeline import build as build_solo_tab

from guitar_tab.guitar.tab_generator import CHORDS, generate_chord_tab, generate_tab


# Compatibility alias for callers that historically imported this helper from app.
restore_project = project.restore


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
app.config["MAX_FORM_MEMORY_SIZE"] = 12 * 1024 * 1024
# The piano-score upload remains implemented, but is temporarily hidden from
# the start screen while the workflow is being reconsidered.
app.config["SHOW_MUSICXML_IMPORT"] = False
app.config["SECRET_KEY"] = os.environ.get("GUITAR_TAB_SECRET_KEY") or secrets.token_hex(32)


def state_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="melody-selection-v1")


def pdf_editor_token(imported, filename):
    """Turn one recognized PDF page into the same editable score state as MusicXML."""
    selection = MelodySelection(imported.notes)
    progression = ChordProgression.from_import(imported.measures, imported.harmonies)
    return state_serializer().dumps(build_score_state(
        selection, filename, progression=progression, notation=imported.notation))


def pdf_tab_editor_token(document, filename, base=None):
    """Sign a PDF-generated TAB document for the dedicated editor."""
    return state_serializer().dumps({
        "kind": "tab_editor", "tab_document": document, "filename": filename,
        "title": filename.rsplit('.', 1)[0] or 'PDF TAB', "selected": None,
        "undo": [], "redo": [], "base": base,
    })


def _tab_editor_state(token):
    try:
        state = state_serializer().loads(token, max_age=STATE_MAX_AGE)
    except BadData as exc:
        raise ValueError('TAB編集の作業情報が無効または期限切れです。PDFからTABを再生成してください。') from exc
    if state.get('kind') != 'tab_editor':
        raise ValueError('TAB編集の作業情報が不正です。')
    state['tab_document'] = tab_document.validate(state['tab_document'])
    state.setdefault('selected', None)
    state.setdefault('undo', [])
    state.setdefault('redo', [])
    return state


def _tab_editor_token(state):
    return state_serializer().dumps({
        "kind": "tab_editor", "tab_document": state["tab_document"],
        "filename": state.get("filename", "TAB"), "title": state.get("title", "TAB編集"),
        "selected": state.get("selected"), "undo": state.get("undo", [])[-20:],
        "redo": state.get("redo", [])[-20:], "base": state.get("base"),
    })


def _tab_editor_key_fifths(state):
    base = state.get('base') or {}
    return int(key_fifths(base.get('notation', {})))


def _recognize_pdf_page(document, page_number):
    """Recognize a PDF page and prepare preview and editor state."""
    imported = recognize_page(document, page_number)
    return imported, recognition_data(imported, page_number), pdf_editor_token(imported, document.file_name)


@app.route('/tab-editor', methods=['GET', 'POST'])
def dedicated_tab_editor():
    token = request.form.get('score_state') if request.method == 'POST' else request.args.get('score_state', '')
    state = None
    error = None
    if token:
        try:
            state = _tab_editor_state(token)
            if request.method == 'POST':
                action = request.form.get('tab_action')
                if action:
                    state, _ = _apply_tab_editor_action(state, {"type": action, **{
                        key: request.form.get(key) for key in ('event_id', 'string', 'fret', 'duration', 'dots', 'tie')
                    }})
                    token = _tab_editor_token(state)
        except ValueError as exc:
            error = str(exc)
    elif request.method == 'POST':
        error = 'TAB編集の作業情報がありません。PDFからTABを生成してください。'
    piano_key_fifths = _tab_editor_key_fifths(state) if state else 0
    piano_score_xml = (tab_document.to_musicxml(
        state['tab_document'], state.get('title', 'TAB編集'), include_tab=False,
        key_fifths=piano_key_fifths, piano=True) if state else '')
    return render_template('dedicated_tab_editor.html', state=state, state_token=token, error=error,
                           layout=tab_document.layout(state['tab_document']) if state else (),
                           piano_score_xml=piano_score_xml,
                           piano_key_label=tab_document.key_label(piano_key_fifths),
                           piano_key_fifths=piano_key_fifths)


def _command_values(command):
    """Coerce only the primitive form values used by the small HTML fallback."""
    result = dict(command)
    for key in ('string', 'fret', 'dots'):
        if key in result and result[key] not in (None, ''):
            try:
                result[key] = int(result[key])
            except (TypeError, ValueError):
                pass
    return result


def _apply_tab_editor_action(state, command):
    action = command.get('type')
    if action in ('undo', 'redo'):
        source, destination = ('undo', 'redo') if action == 'undo' else ('redo', 'undo')
        if not state[source]:
            raise ValueError('戻せるTAB編集がありません。')
        state[destination].append(state['tab_document'])
        state['tab_document'] = state[source].pop()
    else:
        state['undo'] = (state['undo'] + [state['tab_document']])[-20:]
        state['redo'] = []
        state['tab_document'] = tab_document.apply_command(state['tab_document'], _command_values(command))
        if action == 'delete_event' and state.get('selected') == command.get('event_id'):
            state['selected'] = None
    if command.get('event_id') and action != 'delete_event':
        state['selected'] = command['event_id']
    return state, _tab_editor_token(state)


@app.post('/api/tab/command')
def tab_command():
    payload = request.get_json(silent=True) or {}
    try:
        state = _tab_editor_state(payload.get('score_state', ''))
        command = payload.get('command')
        state, token = _apply_tab_editor_action(state, command)
        document = state['tab_document']
        piano_key_fifths = _tab_editor_key_fifths(state)
        return jsonify(document=document, playback_events=tab_document.playback_events(document),
                       piano_score_xml=tab_document.to_musicxml(
                           document, state.get('title', 'TAB編集'), include_tab=False,
                           key_fifths=piano_key_fifths, piano=True),
                       selected=state.get('selected'), state_token=token, warnings=[])
    except (BadData, KeyError, TypeError, ValueError) as exc:
        return jsonify(error=str(exc)), 400


@app.post('/tab-editor/musicxml')
def tab_editor_musicxml():
    try:
        payload = request.get_json(silent=True) or {}
        state = _tab_editor_state(payload.get('score_state', ''))
        xml = tab_document.to_musicxml(
            state['tab_document'], state.get('title', 'TAB編集'),
            key_fifths=_tab_editor_key_fifths(state))
        return send_file(BytesIO(xml.encode('utf-8')), mimetype='application/vnd.recordare.musicxml+xml',
                         as_attachment=True, download_name='guitar-tab.musicxml')
    except (BadData, KeyError, TypeError, ValueError) as exc:
        return jsonify(error=str(exc)), 400


@app.post('/tab-editor/project')
def tab_editor_project():
    try:
        payload = request.get_json(silent=True) or {}
        state = _tab_editor_state(payload.get('score_state', ''))
        base = state.get('base')
        if not base:
            raise ValueError('このTABデータには元楽譜のプロジェクト情報がありません。')
        selection = MelodySelection.from_data(base['selection'])
        progression = ChordProgression.from_data(base['progression'])
        fingering = base.get('fingering') or {'max_fret': 24, 'octave': 0, 'choices': {}, 'locks': {}}
        data = project.snapshot(selection, progression, base.get('notation', {'changes': [], 'warnings': []}),
                                fingering, None, state.get('filename', 'guitar-tab'), None,
                                state['tab_document'])
        metadata = project.track(data)
        content = project.dumps(data, metadata)
        return send_file(BytesIO(content), mimetype='application/json', as_attachment=True,
                         download_name=project.filename(metadata['name']))
    except (BadData, KeyError, TypeError, ValueError) as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/score/command')
def score_command():
    """Apply one validated main-editor command without a page reload."""
    payload = request.get_json(silent=True) or {}
    try:
        state = state_serializer().loads(payload.get('score_state', ''), max_age=STATE_MAX_AGE)
        if state.get('kind') == 'tab_editor':
            raise ValueError('専用TAB編集の状態はメイン楽譜編集APIでは扱えません。')
        updated, history, result = score_commands.apply(
            state, payload.get('command'), state.get('command_history'))
        selection = MelodySelection.from_data(updated['selection'])
        progression = ChordProgression.from_data(updated['progression'])
        data = project.snapshot(selection, progression, updated.get('notation', {}), updated.get('fingering'),
                                updated.get('arrangement'), updated.get('filename', 'guitar-tab'),
                                updated.get('export_settings'), updated.get('tab_document'))
        updated['project'] = project.track(data, updated.get('project'))
        updated['command_history'] = history
        token = state_serializer().dumps(updated)
        preview = None
        preview_error = None
        try:
            fingering, rows, problem = reconcile(selection, updated.get('fingering'))
            if problem:
                preview_error = problem
            elif rows and updated.get('arrangement') is not None:
                preview = build_arrangement_preview(
                    selection, progression, updated.get('notation'), fingering, rows,
                    updated['arrangement'], updated.get('filename', 'ギター譜'))
            elif rows:
                preview = build_tab_preview(
                    selection, progression, updated.get('notation'), fingering, rows,
                    updated.get('filename', 'ギター譜'))
            else:
                preview = build_preview(selection, progression, updated.get('notation'),
                                        updated.get('filename', 'メロディーとコード'))
        except ValueError as exc:
            preview_error = str(exc)
        return jsonify(state_token=token, result=result, history=history,
                       selection=updated['selection'], progression=updated['progression'],
                       fingering=updated.get('fingering'), arrangement=updated.get('arrangement'),
                       project=updated['project'], preview=preview, preview_error=preview_error)
    except (BadData, KeyError, TypeError, ValueError) as exc:
        message = ('作業情報が無効または期限切れです。楽譜を再度読み込んでください。'
                   if isinstance(exc, BadData) else str(exc))
        return jsonify(error=message), 400


@app.route('/pdf', methods=['GET', 'POST'])
def pdf_preview_page():
    data = None
    key = ''
    error = None
    selected = ()
    current = 1
    scale = 1
    rotation = 0
    editor_token = None
    tab_editor_token = None
    recognition = None
    tab_result = None
    if request.method == 'POST':
        try:
            action = request.form.get('action')
            if action == 'upload':
                uploaded = request.files.get('pdf_file')
                if uploaded is None:
                    raise pdf_preview.PdfPreviewError('PDFファイルを選択してください。')
                key, document = pdf_preview.load(uploaded.read(pdf_preview.MAX_PDF_BYTES + 1), uploaded.filename)
                selected = tuple(range(1, len(document.pages) + 1))
            else:
                key = request.form.get('pdf_key', '')
                document = pdf_preview.get(key)
                if document is None:
                    raise pdf_preview.PdfPreviewError('PDFの作業情報が期限切れです。読み込み直してください。')
                current = int(request.form.get('page', '1'))
                scale = min(max(float(request.form.get('scale', '1')), .5), 3)
                rotation = int(request.form.get('rotation', '0')) % 360
                selected = (pdf_preview.selected_pages(request.form.getlist('selected_pages'), len(document.pages))
                            if action == 'targets' else tuple(range(1, len(document.pages) + 1)))
                if action == 'recognize':
                    imported, recognition, editor_token = _recognize_pdf_page(document, current)
                if action == 'generate-tab':
                    imported, recognition, editor_token = _recognize_pdf_page(document, current)
                    capo_value = request.form.get('capo', 'auto')
                    capo = None if capo_value in ('', 'auto') else int(capo_value)
                    tab_result = build_pdf_tab(imported.notes,
                                               hand=request.form.get('hand', 'both'),
                                               mode=request.form.get('conversion_mode', 'auto'),
                                               max_voices=int(request.form.get('max_voices', '3')),
                                               max_fret=int(request.form.get('max_fret', '20')),
                                               fingering_mode=request.form.get('fingering_mode', 'standard'),
                                               key_mode=request.form.get('key_mode', 'major'),
                                               capo=capo, key_fifths=key_fifths(imported.notation),
                                               chords=imported.harmonies)
                    tab_doc = tab_document.from_pipeline(
                        tab_result, [{"number": measure.number, "start": str(measure.start),
                                      "duration": str(measure.duration)} for measure in imported.measures])
                    pdf_selection = MelodySelection(imported.notes)
                    pdf_progression = ChordProgression.from_import(imported.measures, imported.harmonies)
                    tab_editor_token = pdf_tab_editor_token(tab_doc, document.file_name, {
                        'selection': pdf_selection.to_data(), 'progression': pdf_progression.to_data(),
                        'notation': imported.notation,
                        'fingering': {'max_fret': 24, 'octave': 0, 'choices': {}, 'locks': {}},
                    })
            data = {'fileName': document.file_name, 'fileSize': document.file_size,
                    'pageCount': len(document.pages), 'selectedPages': selected,
                    'currentPage': min(max(current, 1), len(document.pages)),
                    'scale': scale, 'rotation': rotation,
                    'images': [{'page': page.number, 'displayImage': page.image}
                               for page in document.pages]}
        except (pdf_preview.PdfPreviewError, ValueError) as exc:
            error = str(exc)
    return render_template('pdf_preview.html', data=data, pdf_key=key, error=error,
                           recognition=recognition, tab_result=tab_result,
                           editor_token=editor_token, tab_editor_token=tab_editor_token)


def render_page(*, selection=None, progression=None, notation=None, fingering_state=None, tab_state=None,
                tab_document_data=None, arrangement_state=None, estimate_state=None, project_state=None,
                output_settings=None, command_history=None, filename="", filters=None, solo_result=None, **context):
    output_settings = export_settings.normalize(output_settings)
    filters = filters or {}
    fingering_rows, fingering_error = (), None
    arrangement_warnings, arrangement_spans, arrangement_rows = [], [], []
    dedicated_tab_token = None
    arrangement_form = {"arr_note_id": "", "role": "bass", "measure_id": "", "offset": "0", "duration": "1", "string": 6, "fret": 0}
    if selection is not None:
        fingering_state, fingering_rows, fingering_error = reconcile(selection, fingering_state)
        tab_state = editor_state(selection, fingering_state, tab_state)
        if arrangement_state is not None and progression is not None:
            arrangement_state = arrangement.sync(arrangement_state, selection, fingering_state, progression, fingering_rows)
            arrangement_warnings, arrangement_spans = arrangement.validate(arrangement_state, arrangement.melody_notes(fingering_rows), progression, fingering_state['max_fret'])
            arrangement_rows = arrangement.extra_notes(arrangement_state)
            selected = next((n for n in arrangement_rows if n.note_id == arrangement_state.get('selected')), None)
            if selected:
                measure = progression.measure_at(selected.start)
                arrangement_form = {'arr_note_id': selected.note_id, 'role': selected.role, 'measure_id': measure.measure_id,
                                    'offset': str(selected.start - measure.start), 'duration': str(selected.duration),
                                    'string': selected.string, 'fret': selected.fret}
        project_data = project.snapshot(selection, progression, notation or {'changes': [], 'warnings': []},
                                        fingering_state, arrangement_state, filename, output_settings,
                                        tab_document_data)
        if tab_document_data is not None:
            dedicated_tab_token = pdf_tab_editor_token(tab_document_data, filename or 'guitar-tab', {
                'selection': selection.to_data(), 'progression': progression.to_data(),
                'notation': notation or {'changes': [], 'warnings': []}, 'fingering': fingering_state,
            })
        project_state = project.track(project_data, project_state)
        context.update(
            notes=selection.notes,
            candidates=filter_notes(selection.notes, filters),
            options={field: filter_options(selection.notes, field) for field in FILTER_FIELDS},
            state_token=state_serializer().dumps(build_score_state(
                selection, filename, filters=filters, progression=progression,
                estimate_state=estimate_state, notation=notation,
                fingering=fingering_state, tab_editor=tab_state,
                tab_document=tab_document_data, arrangement=arrangement_state,
                project=project_state, output_settings=output_settings,
                command_history=command_history)),
        )
    else:
        context["notes"] = None
    results = estimate_sections(selection.notes, progression.measures, estimate_state["settings"]) if estimate_state and selection is not None and progression is not None else ()
    if context.get("estimate_form") is None:
        context["estimate_form"] = estimate_state["settings"] if estimate_state else DEFAULT_SETTINGS
    existing = {i for i, result in enumerate(results)
                if any(e.symbol.kind != "unset" for _, _, events in progression.affected_segments(result.start, result.end) for e in events)}
    preview, preview_error = None, None
    if selection is not None and progression is not None:
        try:
            if fingering_rows and arrangement_state is not None:
                preview = build_arrangement_preview(selection, progression, notation, fingering_state, fingering_rows, arrangement_state, filename)
            elif fingering_rows:
                preview = build_tab_preview(selection, progression, notation, fingering_state, fingering_rows, filename)
            else:
                preview = build_preview(selection, progression, notation, filename or 'メロディーとコード')
        except ValueError as exc:
            preview_error = str(exc)
    return render_template("index.html", chords=CHORDS.keys(), selection=selection,
                           progression=progression, kind_labels=KIND_LABELS,
                           source_labels=SOURCE_LABELS, estimate_state=estimate_state,
                           estimate_results=results, estimate_existing=existing,
                           preview=preview, preview_error=preview_error,
                           arrangement_state=arrangement_state, arrangement_rows=arrangement_rows,
                           arrangement_warnings=arrangement_warnings, arrangement_spans=arrangement_spans,
                           arrangement_form=arrangement_form, arrangement_roles=arrangement.ROLES,
                           project_state=project_state, output_settings=output_settings,
                           project_dirty=bool(project_state and project_state['current_digest'] != project_state['saved_digest']),
                           command_history=command_history,
                           tab_state=tab_state,
                           tab_selected=next((r for r in fingering_rows if tab_state and r["note"].note_id == tab_state["selected"]), None),
                           fingering_state=fingering_state, fingering_rows=fingering_rows, fingering_error=fingering_error,
                           filename=filename, filters=filters, solo_result=solo_result,
                           dedicated_tab_token=dedicated_tab_token, **context)


@app.errorhandler(413)
def upload_too_large(error):
    return render_page(error="アップロードが大きすぎます。MusicXMLは2 MiB以下、プロジェクトは8 MiB以下にしてください。"), 413


@app.post('/project/download')
def download_project():
    try:
        state = state_serializer().loads(request.form.get('score_state', ''), max_age=STATE_MAX_AGE)
        selection = MelodySelection.from_data(state['selection'])
        progression = ChordProgression.from_data(state['progression'])
        data = project.snapshot(selection, progression, state['notation'], state['fingering'],
                                state['arrangement'], state['filename'], state.get('export_settings'),
                                state.get('tab_document'))
        metadata = project.track(data, state.get('project'))
        content = project.dumps(data, metadata)
        # This records the downloaded snapshot, not confirmation that the OS saved it.
        metadata['saved_digest'] = metadata['current_digest']
        state['project'] = metadata
        if request.accept_mimetypes.best == 'application/json':
            response = jsonify(content=content.decode('utf-8'), filename=project.filename(metadata['name']),
                               state_token=state_serializer().dumps(state))
        else:
            response = send_file(BytesIO(content), mimetype='application/json', as_attachment=True,
                                 download_name=project.filename(metadata['name']))
        response.headers['Cache-Control'] = 'no-store'
        return response
    except (BadData, KeyError, ValueError) as exc:
        message = ('作業情報が無効または期限切れです。元の画面に戻り、プロジェクトを開き直してください。'
                   if isinstance(exc, (BadData, KeyError)) else str(exc))
        if request.accept_mimetypes.best == 'application/json':
            return jsonify(error=message), 400
        return render_template('project_download_error.html', error=message), 400


@app.post('/score/<action>')
def export_score(action):
    if action not in ('print', 'musicxml'):
        return 'Not found', 404
    token = request.form.get('score_state', '')
    try:
        state = state_serializer().loads(token, max_age=STATE_MAX_AGE)
        if state.get('tab_document') is not None:
            document = tab_document.validate(state['tab_document'])
            if action == 'musicxml':
                name = project.filename(state.get('project', {}).get('name') or 'ギター譜').removesuffix('.guitar-tab.json') + '.musicxml'
                response = send_file(BytesIO(tab_document.to_musicxml(document, state.get('filename') or 'ギター譜').encode('utf-8')),
                                     mimetype='application/vnd.recordare.musicxml+xml', as_attachment=True,
                                     download_name=name)
            else:
                response = app.make_response(render_template('dedicated_tab_print.html',
                                                              title=state.get('filename') or 'ギター譜',
                                                              layout=tab_document.layout(document)))
            response.headers['Cache-Control'] = 'no-store'
            return response
        result = score_export.prepare(
            MelodySelection.from_data(state['selection']), ChordProgression.from_data(state['progression']),
            state['notation'], state['fingering'], state['arrangement'], state.get('export_settings'),
            state.get('project', {}).get('name') or 'ギター譜')
        acknowledged = request.form.get('acknowledge') == 'yes'
        if result['blockers'] or (result['warnings'] and not acknowledged):
            response = app.make_response((render_template('export_check.html', result=result, action=action,
                                                        state_token=token), 422 if result['blockers'] else 200))
        elif action == 'musicxml':
            name = project.filename(result['settings']['title']).removesuffix('.guitar-tab.json') + '.musicxml'
            response = send_file(BytesIO(result['xml'].encode('utf-8')), mimetype='application/vnd.recordare.musicxml+xml',
                                 as_attachment=True, download_name=name)
        else:
            response = app.make_response(render_template('score_print.html', result=result))
        response.headers['Cache-Control'] = 'no-store'
        return response
    except (BadData, KeyError, ValueError) as exc:
        error = str(exc) if isinstance(exc, ValueError) else '作業情報が無効または期限切れです。元の画面からやり直してください。'
        return render_template('project_download_error.html', error=error), 400


@app.route("/", methods=["GET", "POST"])
@app.post('/project/open', endpoint='open_project')
def index():
    tab = None
    error = None
    frets = ""
    selected_chord = ""
    selection = None
    progression = None
    notation = {}
    fingering_state = None
    tab_state = None
    tab_document_data = None
    arrangement_state = None
    project_state = None
    output_settings = None
    command_history = None
    estimate_state = None
    estimate_form = None
    chord_form = {"event_id": "", "symbol_name": "", "measure_id": "", "offset": "0"}
    filters = {}
    filename = ""
    message = None
    solo_result = None
    response_status = 200

    if request.method == "POST":
        mode = 'project_open' if request.path == '/project/open' else request.form.get("mode", "frets")

        try:
            state = decode_score_state(state_serializer(), request.form.get("score_state"), mode)
            if state:
                restored = restore_score_state(state)
                selection = restored["selection"]
                filename, filters = restored["filename"], restored["filters"]
                progression = restored["progression"]
                estimate_state = restored["estimate_state"]
                notation = restored["notation"]
                fingering_state = restored["fingering_state"]
                tab_state = restored["tab_state"]
                tab_document_data = restored["tab_document_data"]
                arrangement_state = restored["arrangement_state"]
                project_state = restored["project_state"]
                output_settings = restored["output_settings"]
                command_history = restored["command_history"]
            if mode == "musicxml":
                uploaded = request.files.get("musicxml")
                if uploaded is None or not uploaded.filename:
                    raise ValueError("MusicXMLファイルを選択してください。")
                if Path(uploaded.filename).suffix.lower() not in (".musicxml", ".xml"):
                    raise ValueError(".musicxml または .xml を選択してください。.mxl・PDF・画像は未対応です。")
                raw = uploaded.read(MAX_XML_BYTES + 64 * 1024 + 1)
                if len(raw) > MAX_XML_BYTES + 64 * 1024:
                    response_status = 413
                    raise ValueError('アップロードが大きすぎます。MusicXMLは2 MiB以下にしてください。')
                if selection is not None and request.form.get('replace_current') != 'yes':
                    raise ValueError('現在の作業を置き換える確認欄にチェックしてください。')
                generated_tab = tab_document.from_musicxml(raw)
                if generated_tab is not None:
                    # Rebuild the base project from the standard staff only.  This
                    # keeps Save Project usable after opening a TAB export.
                    standard_xml = tab_document.to_musicxml(
                        generated_tab, include_tab=False,
                        key_fifths=tab_document.key_fifths_from_musicxml(raw)).encode('utf-8')
                    imported = parse_score(standard_xml)
                    new_progression = ChordProgression.from_import(imported.measures, imported.harmonies)
                    dedicated_token = pdf_tab_editor_token(generated_tab, uploaded.filename, {
                        'selection': MelodySelection(imported.notes).to_data(),
                        'progression': new_progression.to_data(),
                        'notation': imported.notation,
                        'fingering': {'max_fret': 24, 'octave': 0, 'choices': {}, 'locks': {}},
                    })
                    return redirect(url_for('dedicated_tab_editor', score_state=dedicated_token))
                imported = parse_score(raw)
                new_progression = ChordProgression.from_import(imported.measures, imported.harmonies)
                selection = MelodySelection(imported.notes)
                progression = new_progression
                notation = imported.notation
                fingering_state = None
                tab_state = None
                tab_document_data = None
                arrangement_state = None
                estimate_state = None
                project_state = None
                output_settings = None
                filename, filters = uploaded.filename, {}
            elif mode == 'project_open':
                uploaded = request.files.get('project_file')
                if uploaded is None or not uploaded.filename:
                    raise ValueError('プロジェクトファイルを選択してください。')
                document = project.loads(uploaded.read(project.MAX_PROJECT_BYTES + 1))
                restored = project.restore(document)
                if selection is not None and request.form.get('replace_current') != 'yes':
                    raise ValueError('現在の作業を置き換える確認欄にチェックしてください。')
                selection, progression, fingering_state, arrangement_state, project_state = restored
                tab_document_data = document['data'].get('tab_document')
                output_settings = document['data']['export_settings']
                notation, filename = document['data']['notation'], document['data']['filename']
                filters, tab_state, estimate_state = {}, None, None
                if tab_document_data is not None:
                    dedicated_token = pdf_tab_editor_token(tab_document_data, filename or 'guitar-tab', {
                        'selection': selection.to_data(), 'progression': progression.to_data(),
                        'notation': notation or {'changes': [], 'warnings': []},
                        'fingering': fingering_state,
                    })
                    return redirect(url_for('dedicated_tab_editor', score_state=dedicated_token))
                message = 'プロジェクトを開きました。演奏上の注意と未変換音を確認してください。'
            elif mode == 'export_settings':
                if selection is None:
                    raise ValueError('先に楽譜を開いてください。')
                output_settings = export_settings.normalize({key: request.form.get(key, '') for key in export_settings.DEFAULTS})
                message = '出力設定を反映しました。プロジェクトを保存すると、この設定も保存されます。'
            elif mode == 'project_name':
                if selection is None:
                    raise ValueError('先に楽譜またはプロジェクトを開いてください。')
                new_name = project.name(request.form.get('project_name', ''))
                project_state = {**project_state, 'name': new_name}
                message = 'プロジェクト名を変更しました。ファイルに残すにはプロジェクトを保存してください。'
            elif mode == 'score_state':
                if selection is None or progression is None:
                    raise ValueError('編集する楽譜データがありません。PDFを再認識してください。')
                message = 'PDFの認識結果を編集画面で開きました。メロディーを選択して確定してください。'
            elif mode == 'solo_tab':
                if selection is None:
                    raise ValueError('先にMusicXMLファイルを読み込んでください。')
                capo_value = request.form.get('capo', 'auto')
                solo_result = build_solo_tab(
                    selection.notes,
                    hand=request.form.get('hand', 'both'),
                    mode=request.form.get('solo_mode', 'auto'),
                    max_voices=request.form.get('max_voices', '6'),
                    max_fret=request.form.get('max_fret', '20'),
                    fingering_mode=request.form.get('fingering_mode', 'standard'),
                    capo=None if capo_value in ('', 'auto') else capo_value,
                    key_fifths=key_fifths(notation),
                    key_mode=request.form.get('key_mode', 'major'),
                    chords=progression.events if progression is not None else (),
                )
                message = 'ソロギターTAB譜を生成しました。未変換音と警告を確認してください。'
            elif mode == "arrangement":
                if selection is None or progression is None:
                    raise ValueError("先にMusicXMLファイルを読み込んでください。")
                fingering_state, rows, problem = reconcile(selection, fingering_state)
                if problem:
                    raise ValueError(problem)
                arrangement_state = arrangement.act(arrangement_state, selection, fingering_state, progression, rows,
                                                     request.form.get('arr_action', ''), request.form)
                if tab_state:
                    tab_state['selected'] = None
                message = "編曲の操作を反映しました。演奏上の注意を確認してください。"
            elif mode == "tab_editor":
                if selection is None:
                    raise ValueError("先にMusicXMLファイルを読み込んでください。")
                fingering_state, tab_state = edit(selection, fingering_state, tab_state, request.form.get("tab_action", ""), request.form)
                if arrangement_state:
                    arrangement_state["selected"] = None
                message = "TAB譜の選択・運指を更新しました。"
            elif mode == "fingering":
                if selection is None:
                    raise ValueError("先にMusicXMLファイルを読み込んでください。")
                fingering_state = apply_action(selection, fingering_state, request.form.get("fingering_action", ""), request.form)
                tab_state = None
                message = "ギター用の運指を更新しました。タイでつながる音は同じ運指にそろえています。"
            elif mode == "estimate":
                if selection is None or progression is None:
                    raise ValueError("先にMusicXMLファイルを読み込んでください。")
                action = request.form.get("estimate_action", "")
                if action == "run":
                    estimate_form = {key: request.form.get(key, "").strip() for key in DEFAULT_SETTINGS}
                    estimate_sections(selection.notes, progression.measures, estimate_form)
                    estimate_state = {"settings": estimate_form, "skipped": []}
                    message = "コード候補を推定しました。コード進行は変更していません。"
                else:
                    if estimate_state is None:
                        raise ValueError("先にコード候補を推定してください。")
                    results = estimate_sections(selection.notes, progression.measures, estimate_state["settings"])
                    parts = action.split(":")
                    if not ((len(parts) == 2 and parts[0] == "skip") or (len(parts) == 3 and parts[0] == "adopt")):
                        raise ValueError("表示された区間と候補を選んでください。")
                    try:
                        numbers = [int(part) for part in parts[1:]]
                    except ValueError as exc:
                        raise ValueError("表示された区間と候補を選んでください。") from exc
                    try:
                        index = numbers[0]
                        if not 0 <= index < len(results):
                            raise ValueError
                        result = results[index]
                        if parts[0] == "skip" and len(parts) == 2:
                            estimate_state = {**estimate_state, "skipped": sorted(set(estimate_state["skipped"]) | {index})}
                            message = "この区間の候補を見送りました。コード進行は変更していません。"
                        elif parts[0] == "adopt" and len(parts) == 3:
                            rank = numbers[1]
                            if index in estimate_state["skipped"] or not 0 <= rank < len(result.candidates):
                                raise ValueError
                            progression = progression.apply_interval(
                                result.candidates[rank].symbol, result.start, result.end,
                                replace_existing=request.form.get(f"replace_{index}") == "yes")
                            message = "候補をこの区間に採用しました。区間外のコード進行は維持しています。"
                        else:
                            raise ValueError
                    except (IndexError, ValueError) as exc:
                        if str(exc):
                            raise
                        raise ValueError("表示された区間と候補を選んでください。") from exc
            elif mode == "progression":
                if progression is None:
                    raise ValueError("先にMusicXMLファイルを読み込んでください。")
                action = request.form.get("progression_action", "")
                if action == "save":
                    chord_form = {key: request.form.get(key, "") for key in chord_form}
                    updated = progression.save(chord_form["symbol_name"], chord_form["measure_id"],
                                               chord_form["offset"], chord_form["event_id"])
                    progression = updated
                    chord_form = {"event_id": "", "symbol_name": "", "measure_id": "", "offset": "0"}
                    message = "コード進行を更新しました。同じ位置の同じコードは1つにまとめています。"
                elif action.startswith("edit:"):
                    event = next((e for e in progression.events if e.event_id == action[5:]), None)
                    if event is None:
                        raise ValueError("変更するコードが見つかりません。")
                    measure = progression.measure_at(event.start)
                    chord_form = {"event_id": event.event_id, "symbol_name": event.symbol.name,
                                  "measure_id": measure.measure_id, "offset": str(event.start - measure.start)}
                elif action.startswith("delete:"):
                    progression = progression.delete(action[7:])
                    message = "コードを削除しました。前のコードの有効範囲は次のコードまで延びます。"
                elif action != "cancel":
                    raise ValueError("コード進行の操作が不正です。")
            elif mode == "melody":
                if selection is None:
                    raise ValueError("先にMusicXMLファイルを読み込んでください。")
                new_filters = {field: request.form.get(field, "") for field in FILTER_FIELDS}
                candidates = filter_notes(selection.notes, new_filters)
                action = request.form.get("action", "apply")
                if action not in {"filter", "apply", "bulk", "confirm"} and not action.startswith("remove:"):
                    raise ValueError("メロディーの操作が不正です。")
                visible_ids = {note.note_id for note in filter_notes(selection.notes, filters)}
                selection = selection.update_visible(visible_ids, request.form.getlist("selected_ids"))
                filters = new_filters
                if action == "bulk":
                    selection = selection.select(selection.selected_ids | {note.note_id for note in candidates})
                    message = f"表示条件に一致する{len(candidates)}音を選択に追加しました。"
                elif action.startswith("remove:"):
                    note_id = action.removeprefix("remove:")
                    if note_id not in {note.note_id for note in selection.notes}:
                        raise ValueError("除外する音符が見つかりません。")
                    selection = selection.select(selection.selected_ids - {note_id})
                    message = "音符を選択から除外しました。"
                elif action == "confirm":
                    selection = selection.confirm()
                    message = "メロディーを確定しました。"
                else:
                    message = "選択と表示条件を反映しました。"
            elif mode == "chord":
                selected_chord = request.form.get("chord", "")
                tab = generate_chord_tab(selected_chord)
            else:
                frets = request.form.get("frets", "").strip()
                tab = generate_tab(frets)
        except ValueError as exc:
            error = str(exc)

    return render_page(
        tab=tab,
        error=error,
        frets=frets,
        selected_chord=selected_chord,
        selection=selection,
        progression=progression,
        notation=notation,
        fingering_state=fingering_state,
        tab_state=tab_state,
        tab_document_data=tab_document_data,
        arrangement_state=arrangement_state,
        project_state=project_state,
        output_settings=output_settings,
        command_history=command_history,
        estimate_state=estimate_state,
        estimate_form=estimate_form,
        chord_form=chord_form,
        filename=filename,
        filters=filters,
        message=message,
        solo_result=solo_result,
    ), response_status


if __name__ == "__main__":
    app.run(debug=True)
