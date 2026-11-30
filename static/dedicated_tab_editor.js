(() => {
    const root = document.getElementById('dedicated-tab-editor');
    if (!root) return;
    const stateEl = document.getElementById('tab-document-data');
    let documentData = JSON.parse(stateEl.textContent);
    let stateToken = root.dataset.scoreState;
    let selected = null;
    let selectedStaff = 'tab';
    let audioContext = null;
    let timers = [];
    const activeSources = new Set();
    let cursorFrame = null;
    let playbackStart = 0;
    let playbackBeat = .6;
    let playbackEnd = 0;
    let playbackOutputLatency = 0;
    let pianoOsmd = null;
    let pianoPoints = [];
    let pianoScoreXml = JSON.parse(document.getElementById('tab-piano-score-data')?.textContent || '""');

    const $ = id => document.getElementById(id);
    const status = message => { $('tab-document-status').textContent = message; };
    const eventById = id => documentData.events.find(event => event.event_id === id);

    function render() {
        root.querySelectorAll('.dedicated-tab-event').forEach(button => {
            button.classList.toggle('selected', button.dataset.eventId === selected);
        });
        root.querySelectorAll('.dedicated-piano-note-hit').forEach(note => {
            note.classList.toggle('selected', note.dataset.eventId === selected);
            note.setAttribute('aria-pressed', String(note.dataset.eventId === selected));
        });
        const event = eventById(selected);
        $('tab-selected-label').textContent = event
            ? `選択中：${event.pitch || '休符'}・開始${event.start}・音価${event.duration}`
            : '未選択：TAB譜の数字をクリックしてください。';
        $('tab-selected-note-title').textContent = event
            ? `${event.pitch || '休符'}・${event.rest ? '休符' : `${event.string}弦 ${event.fret}フレット`}`
            : '音符を選択してください';
        $('tab-selected-note-meta').textContent = event
            ? `開始 ${event.start}拍 · ${event.duration}拍${event.dots ? ' · 付点' : ''}` : '';
        $('tab-document-bpm').value = documentData.bpm;
        const disabled = !event || event.rest;
        $('tab-document-string').disabled = disabled;
        $('tab-document-fret').disabled = disabled;
        $('tab-document-duration').disabled = !event;
        $('tab-document-start').disabled = !event;
        $('tab-document-dots').disabled = !event;
        $('tab-document-tie').disabled = !event || event.rest;
        $('tab-document-tie-toggle').disabled = !event || event.rest;
        $('tab-document-apply').disabled = !event;
        $('tab-document-delete').disabled = !event;
        $('tab-document-rest').disabled = !event;
        if (event) {
            $('tab-document-string').value = String(event.string || 1);
            $('tab-document-fret').value = event.fret == null ? 0 : event.fret;
            $('tab-document-duration').value = event.duration;
            $('tab-document-start').value = event.start;
            $('tab-document-dots').value = String(event.dots || 0);
            $('tab-document-tie').value = event.tie || '';
        }
        document.querySelectorAll('[data-tab-duration]').forEach(button => {
            button.classList.toggle('selected', button.dataset.tabDuration === String(event?.duration));
        });
        $('tab-document-dot-toggle').classList.toggle('selected', Boolean(event?.dots));
        $('tab-document-tie-toggle').classList.toggle('selected', Boolean(event?.tie));
        $('tab-document-tie-toggle').textContent = event?.tie ? 'タイ解除' : 'タイ';
        renderFretboard(event);
    }

    function stopCursor() {
        if (cursorFrame !== null) cancelAnimationFrame(cursorFrame);
        cursorFrame = null;
        const cursor = $('tab-playback-cursor-tab');
        if (cursor) cursor.style.display = 'none';
        const pianoCursor = $('tab-playback-cursor-piano');
        if (pianoCursor) pianoCursor.style.display = 'none';
    }

    function cursorPoints(containerId, selector) {
        const sheet = $(containerId);
        if (!sheet) return [];
        const sheetBox = sheet.getBoundingClientRect();
        const unique = new Map();
        sheet.querySelectorAll(selector).forEach(hit => {
            const start = Fraction(hit.dataset.start);
            const box = hit.getBoundingClientRect();
            if (!Number.isFinite(start) || unique.has(start)) return;
            unique.set(start, {start, x: box.left - sheetBox.left + sheet.scrollLeft + box.width / 2});
        });
        return [...unique.values()].sort((a, b) => a.start - b.start);
    }

    function cursorX(points, beat) {
        if (!points.length) return 0;
        if (beat <= points[0].start) return points[0].x;
        for (let index = 1; index < points.length; index += 1) {
            const left = points[index - 1];
            const right = points[index];
            if (beat <= right.start) {
                const ratio = (beat - left.start) / Math.max(.0001, right.start - left.start);
                return left.x + (right.x - left.x) * ratio;
            }
        }
        return points.at(-1).x;
    }

    function moveCursorIn(containerId, cursorId, selector, beat) {
        const sheet = $(containerId);
        const cursor = $(cursorId);
        if (!sheet || !cursor) return;
        const x = cursorX(cursorPoints(containerId, selector), beat);
        cursor.style.left = `${x}px`;
        cursor.style.display = 'block';
        if (x < sheet.scrollLeft + 12 || x > sheet.scrollLeft + sheet.clientWidth - 12) {
            sheet.scrollLeft = Math.max(0, x - sheet.clientWidth * .25);
        }
    }

    function moveCursor(beat) {
        moveCursorIn('dedicated-tab-scroll', 'tab-playback-cursor-tab', '.dedicated-tab-event', beat);
    }

    function buildPianoCursorPoints() {
        const score = $('dedicated-piano-score');
        if (!score) return [];
        const points = new Map();
        // Use the same event-to-note mapping as the selection overlays. This
        // keeps the cursor on the editor's playback timeline even when OSMD
        // normalizes timestamps differently after a duration edit.
        score.querySelectorAll('.dedicated-piano-note-hit').forEach(hit => {
            const beat = Fraction(hit.dataset.start);
            const x = Number(hit.dataset.cursorX);
            if (!Number.isFinite(beat) || points.has(beat)) return;
            if (Number.isFinite(x)) {
                points.set(beat, {start: beat, x});
                return;
            }
            const box = hit.getBoundingClientRect();
            const scoreBox = score.getBoundingClientRect();
            points.set(beat, {start: beat, x: box.left - scoreBox.left + box.width / 2});
        });
        if (points.size) return [...points.values()].sort((a, b) => a.start - b.start);

        // Keep a safe fallback for scores that do not have selectable notes.
        if (!pianoOsmd?.GraphicSheet?.MeasureList) return [];
        const scoreBox = score.getBoundingClientRect();
        for (const measures of pianoOsmd.GraphicSheet.MeasureList) {
            for (const measure of measures || []) {
                for (const entry of measure?.staffEntries || []) {
                    for (const voice of entry.graphicalVoiceEntries || []) {
                        for (const note of voice.notes || []) {
                            const source = note.sourceNote;
                            const element = note.getSVGGElement?.();
                            if (!source || !element || typeof source.getAbsoluteTimestamp !== 'function') continue;
                            const beat = source.getAbsoluteTimestamp().RealValue * 4;
                            if (points.has(beat)) continue;
                            const notehead = element.querySelector?.('.vf-notehead');
                            const target = notehead || element;
                            let box;
                            try { box = target.getBoundingClientRect(); } catch (_) { continue; }
                            points.set(beat, {start: beat, x: box.left - scoreBox.left + box.width / 2});
                        }
                    }
                }
            }
        }
        return [...points.values()].sort((a, b) => a.start - b.start);
    }

    function decoratePianoNotes() {
        const score = $('dedicated-piano-score');
        if (!score || !pianoOsmd?.GraphicSheet?.MeasureList) return;
        score.querySelectorAll('.dedicated-piano-note-hit').forEach(note => note.remove());
        const byStart = new Map();
        documentData.events.filter(event => !event.rest).forEach(event => {
            const key = Fraction(event.start).toFixed(7);
            if (!byStart.has(key)) byStart.set(key, []);
            byStart.get(key).push(event);
        });
        for (const measures of pianoOsmd.GraphicSheet.MeasureList) {
            for (const measure of measures || []) {
                for (const entry of measure?.staffEntries || []) {
                    for (const voice of entry.graphicalVoiceEntries || []) {
                        for (const note of voice.notes || []) {
                            const source = note.sourceNote;
                            const element = note.getSVGGElement?.();
                            if (!source || source.isRest?.() || !element || typeof source.getAbsoluteTimestamp !== 'function') continue;
                            const key = (source.getAbsoluteTimestamp().RealValue * 4).toFixed(7);
                            const candidates = byStart.get(key) || [];
                            const sourceMidi = source.Pitch?.getHalfTone?.();
                            const matchIndex = Number.isFinite(sourceMidi)
                                ? candidates.findIndex(event => midi(event.source_pitch || event.pitch) === sourceMidi)
                                : -1;
                            const event = matchIndex >= 0 ? candidates.splice(matchIndex, 1)[0] : candidates.shift();
                            if (!event) continue;
                            let box;
                            try { box = element.getBBox(); } catch (_) { continue; }
                            const scoreBox = score.getBoundingClientRect();
                            const notehead = element.querySelector?.('.vf-notehead');
                            let cursorX = box.x + box.width / 2;
                            if (notehead) {
                                const noteheadBox = notehead.getBoundingClientRect();
                                cursorX = noteheadBox.left - scoreBox.left + noteheadBox.width / 2;
                            }
                            const hit = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                            hit.setAttribute('x', box.x - 6);
                            hit.setAttribute('y', box.y - 6);
                            hit.setAttribute('width', box.width + 12);
                            hit.setAttribute('height', box.height + 12);
                            hit.setAttribute('rx', '5');
                            hit.dataset.eventId = event.event_id;
                            hit.dataset.start = event.start;
                            hit.dataset.cursorX = String(cursorX);
                            hit.setAttribute('tabindex', '0');
                            hit.setAttribute('role', 'button');
                            hit.setAttribute('aria-label', (event.source_pitch || event.pitch) + '・開始' + event.start + 'を選択');
                            hit.classList.add('dedicated-piano-note-hit');
                            hit.addEventListener('click', () => select(event.event_id, 'piano'));
                            hit.addEventListener('keydown', keyboardEvent => {
                                if (keyboardEvent.key === 'Enter' || keyboardEvent.key === ' ') {
                                    keyboardEvent.preventDefault();
                                    select(event.event_id, 'piano');
                                }
                            });
                            element.ownerSVGElement?.appendChild(hit);
                        }
                    }
                }
            }
        }
        render();
    }

    function movePianoCursor(beat) {
        const viewport = $('dedicated-piano-scroll');
        const score = $('dedicated-piano-score');
        const cursor = $('tab-playback-cursor-piano');
        if (!viewport || !score || !cursor) return;
        if (!pianoPoints.length) pianoPoints = buildPianoCursorPoints();
        const x = cursorX(pianoPoints, beat);
        cursor.style.left = `${x}px`;
        cursor.style.display = 'block';
        if (x < viewport.scrollLeft + 12 || x > viewport.scrollLeft + viewport.clientWidth - 12) {
            viewport.scrollLeft = Math.max(0, x - viewport.clientWidth * .25);
        }
    }

    function animateCursor() {
        if (!audioContext) return;
        // AudioContext.currentTime is the render-clock time. The user hears
        // the oscillator after the graph/device output latency, so compensate
        // the visual cursor by the same amount.
        const elapsed = audioContext.currentTime - playbackStart - playbackOutputLatency;
        const beat = Math.max(0, elapsed / playbackBeat);
        moveCursor(beat);
        movePianoCursor(beat);
        if (beat < playbackEnd) cursorFrame = requestAnimationFrame(animateCursor);
        else stopCursor();
    }

    function startCursor(start, beat, end) {
        playbackStart = start;
        playbackBeat = beat;
        playbackEnd = end;
        const graphLatency = Number(audioContext?.baseLatency || 0);
        const deviceLatency = Number(audioContext?.outputLatency || 0);
        playbackOutputLatency = Math.min(.25, Math.max(0, graphLatency + deviceLatency));
        stopCursor();
        animateCursor();
    }

    function renderFretboard(event) {
        const panel = $('guitar-fretboard-panel');
        const board = $('guitar-fretboard');
        if (!event) {
            panel.hidden = true;
            board.innerHTML = '';
            return;
        }
        panel.hidden = false;
        const targetMidi = event.pitch ? midi(event.pitch) : null;
        $('guitar-fretboard-pitch').textContent = event.rest ? '休符' : (event.pitch || '未変換');
        const labels = {1: '1弦 E4', 2: '2弦 B3', 3: '3弦 G3', 4: '4弦 D3', 5: '5弦 A2', 6: '6弦 E2'};
        const capo = Number(documentData.capo || 0);
        const openMidi = {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40};
        board.innerHTML = '';

        const header = document.createElement('div');
        header.className = 'fretboard-row fretboard-header';
        const empty = document.createElement('span');
        empty.className = 'fretboard-string-label';
        header.appendChild(empty);
        for (let fret = 0; fret <= 24; fret += 1) {
            const label = document.createElement('span');
            label.className = `fretboard-fret-label${fret === 0 ? ' open' : ''}`;
            label.textContent = fret === 0 ? '開放' : fret;
            header.appendChild(label);
        }
        board.appendChild(header);

        for (let string = 1; string <= 6; string += 1) {
            const row = document.createElement('div');
            row.className = 'fretboard-row';
            const label = document.createElement('span');
            label.className = 'fretboard-string-label';
            label.textContent = labels[string];
            row.appendChild(label);
            for (let fret = 0; fret <= 24; fret += 1) {
                const button = document.createElement('button');
                const noteMidi = openMidi[string] + fret + capo;
                button.type = 'button';
                button.className = `fretboard-fret${fret === 0 ? ' open' : ''}`;
                if (targetMidi != null && noteMidi === targetMidi) button.classList.add('same-pitch');
                if (!event.rest && event.string === string && event.fret === fret) button.classList.add('selected');
                button.textContent = pitchName(noteMidi);
                button.title = `${string}弦 ${fret === 0 ? '開放' : `${fret}フレット`}・${pitchName(noteMidi)}`;
                button.setAttribute('aria-label', button.title);
                button.addEventListener('click', () => safe(async () => {
                    const guitarPitch = eventById(selected)?.pitch;
                    if (guitarPitch) previewGuitarNote(guitarPitch);
                    await command({type: 'set_position', event_id: selected, string, fret});
                }));
                row.appendChild(button);
            }
            board.appendChild(row);
        }
    }

    async function renderPianoScore(xml) {
        if (!xml || !window.opensheetmusicdisplay) return;
        pianoScoreXml = xml;
        if (!pianoOsmd) {
            pianoOsmd = new opensheetmusicdisplay.OpenSheetMusicDisplay('dedicated-piano-score', {
                // OSMD's Endless format still uses the visible container width
                // as a system width and wraps dense measures. Use a wide
                // custom page so the score remains one horizontal strip.
                pageFormat: '10000x1000',
                drawTitle: false, drawPartNames: false, drawMeasureNumbers: true,
            });
        }
        await pianoOsmd.load(xml);
        pianoOsmd.render();
        decoratePianoNotes();
        pianoPoints = buildPianoCursorPoints();
    }

    function drawGrid() {
        const labels = {1: 'e', 2: 'B', 3: 'G', 4: 'D', 5: 'A', 6: 'E'};
        root.querySelectorAll('.dedicated-measure').forEach(measure => {
            const number = measure.dataset.measure;
            const target = measure.querySelector('.dedicated-tab-lines');
            const source = documentData.measures.find(item => item.number === number);
            const events = documentData.events.filter(event => source &&
                Fraction(event.start) >= Fraction(source.start) && Fraction(event.start) < Fraction(source.start) + Fraction(source.duration));
            const measureStart = Fraction(source.start);
            const measureDuration = Fraction(source.duration);
            // Keep leading rests as real columns and size every column by its
            // elapsed interval.  This makes the TAB onset positions follow
            // the piano notation after an edit, instead of spacing all notes
            // evenly regardless of their rhythm.
            const starts = [...new Set([source.start, ...events.map(event => event.start)].map(Fraction))]
                .sort((a, b) => a - b);
            target.innerHTML = '';
            for (let string = 1; string <= 6; string += 1) {
                const line = document.createElement('div');
                line.className = 'dedicated-tab-line';
                line.innerHTML = `<span class="dedicated-string-label">${labels[string]}|</span>`;
                for (let index = 0; index < starts.length; index += 1) {
                    const start = starts[index];
                    const next = index + 1 < starts.length ? starts[index + 1] : measureStart + measureDuration;
                    const width = `${((next - start) / measureDuration) * 100}%`;
                    const cell = document.createElement('span');
                    cell.className = 'dedicated-tab-cell';
                    cell.style.setProperty('--tab-column-width', width);
                    const same = events.filter(event => Fraction(event.start) === start && (event.string === string || (event.rest && string === 1) || (!event.rest && event.string == null && string === 1)));
                    if (same.length) {
                        const event = same[0];
                        const button = document.createElement('button');
                        button.type = 'button';
                        button.className = `dedicated-tab-event${event.event_id === selected ? ' selected' : ''}${event.rest ? ' rest' : ''}${!event.rest && event.string == null ? ' missing' : ''}${event.tie ? ` tie-${event.tie}` : ''}`;
                        button.dataset.eventId = event.event_id;
                        button.dataset.start = String(start);
                        button.textContent = event.rest ? '𝄽' : (event.string == null ? '×' : event.fret);
                        button.setAttribute('aria-label', `${event.event_id}・${string}弦・${event.fret ?? (event.rest ? '休符' : '未変換')}${event.tie ? `・タイ${event.tie}` : ''}`);
                        button.addEventListener('click', () => select(event.event_id));
                        cell.appendChild(button);
                    } else cell.textContent = '-';
                    line.appendChild(cell);
                }
                target.appendChild(line);
            }
        });
        render();
    }

    // Exact rational comparison for the bounded editor view.
    function Fraction(value) {
        const [a, b = '1'] = String(value).split('/');
        return Number(a) / Number(b);
    }

    function dotFactor(dots) {
        return 2 - (1 / (2 ** Number(dots || 0)));
    }

    function durationForDots(event, duration, dots) {
        const requested = Fraction(duration);
        const current = Fraction(event.duration);
        // When only the dot count changes, preserve the written base value
        // and update the actual timeline length as well.
        if (requested === current) {
            return current / dotFactor(event.dots) * dotFactor(dots);
        }
        return requested;
    }

    async function command(command) {
        const response = await fetch('/api/tab/command', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({score_state: stateToken, command}),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'TAB編集に失敗しました。');
        documentData = result.document;
        stateToken = result.state_token;
        selected = result.selected || selected;
        drawGrid();
        await renderPianoScore(result.piano_score_xml);
        status('変更を反映しました。');
    }

    function select(eventId, staff = 'tab') {
        stop();
        selected = eventId;
        selectedStaff = staff;
        render();
        const event = eventById(eventId);
        if (event && !event.rest && event.pitch) previewGuitarNote(event.pitch);
        status(`${eventId}を選択中です。`);
    }

    async function safe(action) {
        try { await action(); } catch (error) { status(error.message); }
    }

    $('tab-document-apply').addEventListener('click', () => safe(async () => {
        const event = eventById(selected);
        if (!event) return;
        if (!event.rest) await command({type: 'set_position', event_id: selected,
            string: Number($('tab-document-string').value), fret: Number($('tab-document-fret').value)});
        await command({type: 'set_start', event_id: selected, start: $('tab-document-start').value});
        const durationOption = $('tab-document-duration').selectedOptions[0];
        const optionDots = Number(durationOption?.dataset.dots || 0);
        const durationValue = $('tab-document-duration').value;
        const durationChanged = Fraction(durationValue) !== Fraction(event.duration);
        const requestedDots = durationChanged ? optionDots : Number($('tab-document-dots').value);
        await command({type: 'set_duration', event_id: selected,
            duration: durationForDots(event, durationValue, requestedDots),
            dots: requestedDots});
        await command({type: 'set_tie', event_id: selected, tie: $('tab-document-tie').value || null,
            staff: selectedStaff});
    }));
    document.querySelectorAll('[data-tab-duration]').forEach(button => button.addEventListener('click', () => safe(async () => {
        if (!eventById(selected)) throw new Error('先にTAB譜の音符を選択してください。');
        await command({type: 'set_duration', event_id: selected, duration: button.dataset.tabDuration, dots: 0});
    })));
    $('tab-document-dot-toggle').addEventListener('click', () => safe(async () => {
        const event = eventById(selected);
        if (!event) throw new Error('先にTAB譜の音符を選択してください。');
        const dots = event.dots ? 0 : 1;
        await command({type: 'set_duration', event_id: selected,
            duration: durationForDots(event, event.duration, dots), dots});
    }));
    function tieNeighbor(event, direction) {
        const piano = selectedStaff === 'piano';
        const start = Fraction(event.start);
        const finish = start + Fraction(event.duration);
        const candidates = documentData.events.filter(other => {
            if (other.event_id === event.event_id || other.rest) return false;
            const samePitch = piano
                ? (other.source_pitch || other.pitch) === (event.source_pitch || event.pitch)
                : other.pitch === event.pitch && other.string === event.string;
            if (!samePitch) return false;
            return direction === 'next'
                ? Fraction(other.start) === finish
                : Fraction(other.start) + Fraction(other.duration) === start;
        });
        return candidates.sort((left, right) => Fraction(left.start) - Fraction(right.start))[0];
    }

    $('tab-document-tie-toggle').addEventListener('click', () => safe(async () => {
        const event = eventById(selected);
        if (!event || event.rest) throw new Error('先に休符ではない音符を選択してください。');
        if (event.tie) {
            await command({type: 'set_tie', event_id: selected, tie: null, staff: selectedStaff});
            return;
        }
        const tieType = tieNeighbor(event, 'previous') ? 'stop' : 'start';
        await command({type: 'set_tie', event_id: selected, tie: tieType, staff: selectedStaff});
    }));
    $('tab-document-delete').addEventListener('click', () => safe(async () => {
        if (!selected) return;
        await command({type: 'delete_event', event_id: selected});
        selected = null;
        render();
    }));
    $('tab-document-rest').addEventListener('click', () => safe(async () => {
        if (!selected) return;
        const event = eventById(selected);
        if (!event) return;
        await command({type: 'set_rest', event_id: selected, rest: !event.rest,
            string: Number($('tab-document-string').value), fret: Number($('tab-document-fret').value)});
    }));
    $('tab-document-add').addEventListener('click', () => safe(async () => {
        await command({type: 'add_event', event: {
            event_id: null, source_note_id: null, role: 'melody',
            start: $('tab-document-add-start').value, duration: $('tab-document-add-duration').value,
            pitch: null, string: Number($('tab-document-add-string').value),
            fret: Number($('tab-document-add-fret').value), tie: null, dots: 0, rest: false,
        }});
        selected = documentData.events[documentData.events.length - 1].event_id;
        drawGrid();
    }));
    $('tab-document-add-rest').addEventListener('click', () => safe(async () => {
        await command({type: 'add_event', event: {
            event_id: null, source_note_id: null, role: 'melody',
            start: $('tab-document-add-start').value, duration: $('tab-document-add-duration').value,
            pitch: null, string: null, fret: null, tie: null, dots: 0, rest: true,
        }});
        selected = documentData.events[documentData.events.length - 1].event_id;
        drawGrid();
    }));
    $('tab-document-undo').addEventListener('click', () => safe(() => command({type: 'undo'})));
    $('tab-document-redo').addEventListener('click', () => safe(() => command({type: 'redo'})));
    $('tab-document-bpm-apply').addEventListener('click', () => safe(async () => {
        const bpm = Number($('tab-document-bpm').value);
        await command({type: 'set_bpm', bpm});
        status(`BPMを${bpm}に変更しました。`);
    }));

    $('tab-document-save').addEventListener('click', () => safe(async () => {
        const response = await fetch('/tab-editor/project', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({score_state: stateToken})});
        if (!response.ok) throw new Error((await response.json()).error || 'プロジェクト保存に失敗しました。');
        const blob = await response.blob();
        const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = 'guitar-tab.guitar-tab.json'; link.click();
        status('プロジェクトを保存しました。');
    }));
    $('tab-document-xml').addEventListener('click', () => safe(async () => {
        const response = await fetch('/tab-editor/musicxml', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({score_state: stateToken})});
        if (!response.ok) throw new Error((await response.json()).error || 'MusicXML出力に失敗しました。');
        const blob = await response.blob();
        const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = 'guitar-tab.musicxml'; link.click();
        status('MusicXMLを出力しました。');
    }));
    $('tab-document-print').addEventListener('click', () => window.print());

    function audio() {
        audioContext ||= new (window.AudioContext || window.webkitAudioContext)();
        if (audioContext.state === 'suspended') audioContext.resume();
        return audioContext;
    }

    function registerSource(source) {
        activeSources.add(source);
        source.onended = () => activeSources.delete(source);
        return source;
    }

    // A short additive, filtered triangle-wave voice gives the TAB editor a
    // plucked-string character without requiring an external soundfont.
    function playGuitarMidi(noteMidi, when, duration) {
        const context = audio();
        const end = when + Math.max(.18, duration);
        const filter = context.createBiquadFilter();
        const output = context.createGain();
        filter.type = 'lowpass';
        filter.frequency.setValueAtTime(3600, when);
        filter.frequency.exponentialRampToValueAtTime(900, end);
        filter.Q.value = .7;
        output.gain.setValueAtTime(.0001, when);
        output.gain.exponentialRampToValueAtTime(.2, when + .008);
        output.gain.exponentialRampToValueAtTime(.0001, end);
        filter.connect(output).connect(context.destination);
        const frequency = 440 * Math.pow(2, (noteMidi - 69) / 12);
        for (const partial of [{ratio: 1, type: 'triangle', level: 1},
            {ratio: 2, type: 'sine', level: .32}, {ratio: 3, type: 'sine', level: .12}]) {
            const oscillator = registerSource(context.createOscillator());
            const partialGain = context.createGain();
            oscillator.type = partial.type;
            oscillator.frequency.setValueAtTime(frequency * partial.ratio, when);
            partialGain.gain.value = partial.level;
            oscillator.connect(partialGain).connect(filter);
            oscillator.start(when);
            oscillator.stop(end + .05);
        }
    }

    function previewGuitarMidi(noteMidi) {
        try {
            stopSources();
            playGuitarMidi(noteMidi, audio().currentTime + .01, .75);
        } catch (error) {
            status(`音を再生できませんでした：${error.message}`);
        }
    }

    function previewGuitarNote(pitch) {
        if (pitch) previewGuitarMidi(midi(pitch));
    }

    function stopSources() {
        const sources = [...activeSources];
        activeSources.clear();
        sources.forEach(source => {
            try { source.stop(); } catch (_) { /* already stopped */ }
        });
    }

    function stop(announce = true) {
        timers.forEach(timer => clearTimeout(timer));
        timers = [];
        stopSources();
        stopCursor();
        $('tab-document-stop').disabled = true;
        if (announce) status('再生を停止しました。');
    }

    function playbackEvents() {
        const chains = [];
        const source = documentData.events
            .filter(event => !event.rest && event.pitch)
            .sort((left, right) => Fraction(left.start) - Fraction(right.start)
                || String(left.event_id).localeCompare(String(right.event_id)));
        for (const event of source) {
            const start = Fraction(event.start);
            const end = start + Fraction(event.duration);
            const noteMidi = midi(event.pitch);
            const continuing = event.tie === 'stop' || event.tie === 'continue';
            const chain = continuing && chains.find(candidate =>
                candidate.open && candidate.midi === noteMidi && candidate.end === start);
            if (chain) {
                chain.end = end;
                chain.open = event.tie === 'continue';
                continue;
            }
            chains.push({start, end, midi: noteMidi,
                open: event.tie === 'start' || event.tie === 'continue'});
        }
        return chains;
    }

    $('tab-document-stop').addEventListener('click', stop);
    $('tab-document-play').addEventListener('click', async () => {
        stop(false);
        const context = audio();
        // The first user gesture may resume a suspended AudioContext
        // asynchronously. Schedule the notes and start the cursor only after
        // the same audio clock is running, otherwise the cursor can jump
        // ahead of the first guitar note.
        if (context.state === 'suspended') await context.resume();
        const start = context.currentTime + .03;
        const beat = 60 / Number(documentData.bpm || 100);
        for (const event of playbackEvents()) {
            playGuitarMidi(event.midi, start + event.start * beat,
                Math.max(.08, (event.end - event.start) * beat));
        }
        $('tab-document-stop').disabled = false;
        status('再生中です。');
        startCursor(start, beat, Fraction(documentData.end));
        timers.push(setTimeout(() => {
            stopCursor();
            $('tab-document-stop').disabled = true;
            status('再生が終わりました。');
        }, (Fraction(documentData.end) * beat + playbackOutputLatency + .2) * 1000));
    });

    function midi(pitch) {
        const match = /^([A-G])([#b]?)(-?\d+)$/.exec(pitch);
        const pcs = {C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11};
        return (Number(match[3]) + 1) * 12 + pcs[match[1]] + (match[2] === '#' ? 1 : match[2] === 'b' ? -1 : 0);
    }

    function pitchName(value) {
        const names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
        return `${names[((value % 12) + 12) % 12]}${Math.floor(value / 12) - 1}`;
    }

    document.addEventListener('keydown', event => {
        if (!selected || event.target.matches('input, select, textarea')) return;
        const input = $('tab-document-fret');
        if (/^\d$/.test(event.key)) { input.value = `${input.value === '0' ? '' : input.value}${event.key}`.slice(-2); event.preventDefault(); }
        else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') { input.value = Math.max(0, Math.min(24, Number(input.value || 0) + (event.key === 'ArrowUp' ? 1 : -1))); event.preventDefault(); }
        else if (event.key === 'Enter') { $('tab-document-apply').click(); event.preventDefault(); }
        else if (event.key === 'Escape') render();
        else if (event.key === 'Delete') $('tab-document-delete').click();
    });
    $('tab-document-string').addEventListener('change', () => {
        const fret = Number($('tab-document-fret').value);
        const guitarPitch = eventById(selected)?.pitch;
        if (selected && guitarPitch && Number.isInteger(fret)) previewGuitarNote(guitarPitch);
    });
    $('tab-document-fret').addEventListener('change', () => {
        const fret = Number($('tab-document-fret').value);
        const guitarPitch = eventById(selected)?.pitch;
        if (selected && guitarPitch && Number.isInteger(fret)) previewGuitarNote(guitarPitch);
    });
    root.querySelectorAll('.dedicated-tab-event').forEach(button => button.addEventListener('click', () => select(button.dataset.eventId)));
    render();
    renderPianoScore(pianoScoreXml).catch(error => status(`ピアノ譜を表示できませんでした：${error.message}`));
})();
