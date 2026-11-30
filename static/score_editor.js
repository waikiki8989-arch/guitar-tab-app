/* Main score rhythm editor: selection overlays, inspector commands, and preview refresh. */
(() => {
    const root = document.querySelector('[data-score-editor]');
    if (!root) return;

    let stateToken = root.dataset.scoreState;
    let selected = root.dataset.selectedNote || null;
    let data = JSON.parse(document.getElementById('score-preview-data')?.textContent || 'null');
    let osmd = null;
    let addMode = false;
    let addStart = null;

    const $ = id => document.getElementById(id);
    const fields = $('score-editor-fields');
    const empty = $('score-editor-empty');
    const status = message => { $('score-editor-status').textContent = message; };
    const noteMap = () => data?.note_map || [];
    const note = id => noteMap().find(item => item.note_id === id);
    const fraction = value => {
        const [numerator, denominator = '1'] = String(value).split('/');
        return Number(numerator) / Number(denominator);
    };

    function syncStateToken(token) {
        document.querySelectorAll('input[name="score_state"]').forEach(input => {
            if (input.form?.action.includes('/tab-editor')) return;
            input.value = token;
        });
        document.querySelectorAll('[data-score-state]').forEach(element => {
            if (element !== root) element.dataset.scoreState = token;
        });
        root.dataset.scoreState = token;
    }

    function renderHistory(history) {
        const undo = $('score-editor-undo');
        const redo = $('score-editor-redo');
        if (undo) undo.disabled = !history?.undo?.length;
        if (redo) redo.disabled = !history?.redo?.length;
    }

    function ensureDurationOption(value) {
        const select = $('score-editor-duration');
        if ([...select.options].some(option => option.value === String(value))) return;
        const option = document.createElement('option');
        option.value = String(value);
        option.textContent = `${value}拍`;
        select.appendChild(option);
    }

    function render() {
        const current = note(selected);
        empty.hidden = Boolean(current);
        fields.hidden = !current;
        $('score-editor-selection-badge').textContent = current ? '選択中' : '未選択';
        $('score-editor-selection-badge').classList.toggle('is-selected', Boolean(current));
        document.querySelectorAll('.score-note-hit').forEach(element => {
            element.classList.toggle('selected', element.dataset.noteId === selected);
            element.setAttribute('aria-pressed', String(element.dataset.noteId === selected));
        });
        if (!current) return;
        $('score-editor-note-label').textContent = `${current.pitch || '音符'}・小節${current.measure || '未指定'}`;
        $('score-editor-note-meta').textContent = `開始 ${current.start}拍 · ${current.duration}拍${current.dots ? ' · 付点' : ''}`;
        $('score-editor-pitch').value = current.pitch || '';
        $('score-editor-start').value = String(current.start);
        ensureDurationOption(current.duration);
        $('score-editor-duration').value = String(current.duration);
        $('score-editor-dots').value = String(current.dots || 0);
        $('score-editor-tie').value = current.tie || '';
        $('score-editor-tuplet').value = current.tuplet_actual
            ? `${current.tuplet_actual}:${current.tuplet_normal}` : '';
        document.querySelectorAll('[data-note-duration]').forEach(button => {
            button.classList.toggle('selected', button.dataset.noteDuration === String(current.duration));
        });
        $('score-editor-dot-toggle').classList.toggle('selected', Number(current.dots || 0) > 0);
    }

    function decorateScore() {
        if (!osmd || data?.guitar || !osmd.GraphicSheet?.MeasureList) return;
        const sheet = document.getElementById('score-sheet');
        sheet.querySelectorAll('.score-note-hit, .score-duration-handle').forEach(element => element.remove());
        const byStart = new Map();
        noteMap().forEach(item => {
            const key = Number(item.start).toFixed(7);
            if (!byStart.has(key)) byStart.set(key, []);
            byStart.get(key).push(item);
        });
        for (const measures of osmd.GraphicSheet.MeasureList) {
            for (const measure of measures) {
                if (!measure) continue;
                for (const entry of measure.staffEntries || []) {
                    for (const voice of entry.graphicalVoiceEntries || []) {
                        for (const graphicalNote of voice.notes || []) {
                            if (graphicalNote.sourceNote?.isRest?.()) continue;
                            const key = (graphicalNote.sourceNote.getAbsoluteTimestamp().RealValue * 4).toFixed(7);
                            const mapped = byStart.get(key)?.shift();
                            const element = graphicalNote.getSVGGElement?.();
                            if (!mapped || !element) continue;
                            let box;
                            try { box = element.getBBox(); } catch (_) { continue; }
                            const svg = element.ownerSVGElement;
                            if (!svg) continue;
                            const hit = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                            hit.setAttribute('x', box.x - 5); hit.setAttribute('y', box.y - 5);
                            hit.setAttribute('width', box.width + 10); hit.setAttribute('height', box.height + 10);
                            hit.setAttribute('rx', '4'); hit.dataset.noteId = mapped.note_id;
                            hit.dataset.start = String(mapped.start);
                            hit.setAttribute('tabindex', '0'); hit.setAttribute('role', 'button');
                            hit.setAttribute('aria-label', `${mapped.pitch || '音符'}・小節${mapped.measure || ''}・開始${mapped.start}を選択`);
                            hit.classList.add('score-note-hit');
                            hit.addEventListener('click', () => select(mapped.note_id));
                            hit.addEventListener('keydown', event => {
                                if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(mapped.note_id); }
                            });
                            svg.appendChild(hit);
                            const handle = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                            handle.setAttribute('x', box.x + box.width - 3); handle.setAttribute('y', box.y - 3);
                            handle.setAttribute('width', '8'); handle.setAttribute('height', box.height + 6);
                            handle.setAttribute('rx', '3'); handle.classList.add('score-duration-handle');
                            handle.setAttribute('aria-label', '音価をドラッグして変更');
                            handle.setAttribute('tabindex', '0');
                            handle.addEventListener('pointerdown', event => startDurationDrag(event, mapped.note_id));
                            svg.appendChild(handle);
                        }
                    }
                }
            }
        }
        render();
    }

    function fractionString(value) {
        const units = Math.max(1, Math.round(value * 16));
        const divisor = [16, 8, 4, 2, 1].find(item => units % item === 0) || 16;
        const numerator = units / divisor;
        const denominator = 16 / divisor;
        return denominator === 1 ? String(numerator) : `${numerator}/${denominator}`;
    }

    function pixelsPerBeat() {
        const points = [...document.querySelectorAll('.score-note-hit, .tab-hit')].map(element => {
            const box = element.getBBox();
            return {x: box.x + box.width / 2, start: Number(element.dataset.start)};
        }).sort((a, b) => a.start - b.start);
        const ratios = [];
        for (let i = 1; i < points.length; i++) {
            const beat = points[i].start - points[i - 1].start;
            if (beat > 0 && Math.abs(points[i].x - points[i - 1].x) > 2) ratios.push(Math.abs(points[i].x - points[i - 1].x) / beat);
        }
        return ratios.sort((a, b) => a - b)[Math.floor(ratios.length / 2)] || 40;
    }

    function startDurationDrag(event, noteId) {
        event.preventDefault();
        event.stopPropagation();
        const current = note(noteId);
        if (!current) return;
        selected = noteId;
        const startX = event.clientX;
        const initial = fraction(current.duration);
        const unit = pixelsPerBeat();
        const move = moveEvent => {
            const duration = Math.max(1 / 16, initial + (moveEvent.clientX - startX) / unit);
            const value = fractionString(duration);
            ensureDurationOption(value);
            $('score-editor-duration').value = value;
            status(`音価を${value}拍に仮変更中です。離すと適用します。`);
        };
        const up = async upEvent => {
            document.removeEventListener('pointermove', move);
            document.removeEventListener('pointerup', up);
            const duration = $('score-editor-duration').value;
            try {
                await command({type: 'set_duration', note_id: noteId, start: current.start, duration,
                    dots: Number($('score-editor-dots').value), tie: $('score-editor-tie').value,
                    ...parseTuplet($('score-editor-tuplet').value)});
            } catch (error) { status(error.message); }
        };
        document.addEventListener('pointermove', move);
        document.addEventListener('pointerup', up, {once: true});
    }

    function parseTuplet(value) {
        if (!value) return {tuplet_actual: null, tuplet_normal: null};
        const [actual, normal] = value.split(':').map(Number);
        return {tuplet_actual: actual, tuplet_normal: normal};
    }

    function setAddMode(value) {
        addMode = value;
        $('score-editor-add-fields').hidden = !value;
        $('score-editor-add-mode').textContent = value ? '追加位置を選択中（クリックで解除）' : '楽譜上で音符を追加';
        if (!value) addStart = null;
    }

    function chooseAddPosition(noteId) {
        const current = note(noteId);
        if (!current) return;
        addStart = current.start;
        $('score-editor-add-pitch').value = current.pitch;
        $('score-editor-add-fields').hidden = false;
        status(`小節${current.measure}・開始${current.start}に追加します。`);
    }

    function chooseBlankAddPosition(event) {
        const hits = [...document.querySelectorAll('.score-note-hit, .tab-hit')];
        if (!hits.length) return;
        const nearest = hits.reduce((best, hit) => {
            const box = hit.getBoundingClientRect();
            const distance = Math.hypot(event.clientX - (box.left + box.width / 2), event.clientY - (box.top + box.height / 2));
            return !best || distance < best.distance ? {hit, box, distance} : best;
        }, null);
        const unit = pixelsPerBeat() * (window.devicePixelRatio || 1);
        const raw = Number(nearest.hit.dataset.start) + (event.clientX - (nearest.box.left + nearest.box.width / 2)) / unit;
        const start = Math.max(0, Math.min(Number(data.end || 0), Math.round(raw * 4) / 4));
        const current = note(nearest.hit.dataset.noteId || nearest.hit.dataset.tabNote);
        if (!current) return;
        addStart = start;
        $('score-editor-add-pitch').value = current.pitch;
        $('score-editor-add-fields').hidden = false;
        status(`楽譜上の空き位置（開始${start}）に追加します。`);
    }

    function select(noteId) {
        if (!note(noteId)) return;
        selected = noteId;
        render();
        status('音符を選択中です。');
    }

    async function command(value) {
        const response = await fetch('/api/score/command', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({score_state: stateToken, command: value}),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || '楽譜の編集に失敗しました。');
        stateToken = result.state_token;
        data = result.preview;
        syncStateToken(stateToken);
        renderHistory(result.history);
        window.dispatchEvent(new CustomEvent('score-state-changed', {detail: {
            stateToken, data, result,
        }}));
        if (window.scorePlayer && data) await window.scorePlayer.replacePreview(data);
        decorateScore();
        render();
        status(result.preview_error || '変更を反映しました。');
        return result;
    }

    async function safe(action) {
        try { await action(); } catch (error) { status(error.message); }
    }

    $('score-editor-apply').addEventListener('click', () => safe(() => command({
        type: 'set_duration', note_id: selected,
        start: $('score-editor-start').value,
        duration: $('score-editor-duration').value,
        dots: Number($('score-editor-dots').value),
        tie: $('score-editor-tie').value,
        ...parseTuplet($('score-editor-tuplet').value),
    })));
    document.querySelectorAll('[data-note-duration]').forEach(button => button.addEventListener('click', () => safe(() => {
        const current = note(selected);
        if (!current) throw new Error('先に楽譜上の音符を選択してください。');
        return command({type: 'set_duration', note_id: selected, start: current.start,
            duration: button.dataset.noteDuration, dots: Number($('score-editor-dots').value),
            tie: $('score-editor-tie').value, ...parseTuplet($('score-editor-tuplet').value)});
    })));
    $('score-editor-dot-toggle').addEventListener('click', () => safe(() => {
        const current = note(selected);
        if (!current) throw new Error('先に楽譜上の音符を選択してください。');
        const dots = Number(current.dots || 0) > 0 ? 0 : 1;
        return command({type: 'set_duration', note_id: selected, start: current.start,
            duration: current.duration, dots, tie: current.tie,
            ...parseTuplet($('score-editor-tuplet').value)});
    }));
    $('score-editor-pitch-apply').addEventListener('click', () => safe(() => command({
        type: 'set_pitch', note_id: selected, pitch: $('score-editor-pitch').value,
    })));
    $('score-editor-pitch').addEventListener('keydown', event => {
        if (event.key === 'Enter') {
            event.preventDefault();
            $('score-editor-pitch-apply').click();
        }
    });
    $('score-editor-delete').addEventListener('click', () => safe(async () => {
        if (!note(selected)) throw new Error('先に楽譜上の音符を選択してください。');
        await command({type: 'delete_note', note_id: selected});
        selected = null;
        render();
        status('音符を削除しました。');
    }));
    $('score-editor-split').addEventListener('click', () => safe(() => {
        const current = note(selected);
        if (!current) return;
        return command({type: 'split_note', note_id: selected, offset: String(fraction(current.duration) / 2)});
    }));
    $('score-editor-merge').addEventListener('click', () => safe(() => {
        const current = note(selected);
        if (!current) return;
        const ordered = [...noteMap()].sort((a, b) => fraction(a.start) - fraction(b.start));
        const index = ordered.findIndex(item => item.note_id === selected);
        const adjacent = ordered[index - 1] || ordered[index + 1];
        if (!adjacent) throw new Error('結合できる前後の音符がありません。');
        return command({type: 'merge_notes', note_ids: [adjacent.note_id, selected]});
    }));
    $('score-editor-undo').addEventListener('click', () => safe(() => command({type: 'undo'})));
    $('score-editor-redo').addEventListener('click', () => safe(() => command({type: 'redo'})));
    $('score-editor-add-mode').addEventListener('click', () => setAddMode(!addMode));
    $('score-editor-add-cancel').addEventListener('click', () => setAddMode(false));
    $('score-editor-add-commit').addEventListener('click', () => safe(async () => {
        if (addStart === null) throw new Error('先に楽譜上の追加位置をクリックしてください。');
        const result = await command({type: 'add_note', pitch: $('score-editor-add-pitch').value,
            start: String(addStart), duration: $('score-editor-add-duration').value, selected: true});
        const notes = result.selection?.notes || [];
        selected = notes.at(-1)?.note_id || selected;
        setAddMode(false);
    }));
    $('score-sheet').addEventListener('click', event => {
        if (!addMode) return;
        const hit = event.target.closest?.('.score-note-hit, .tab-hit');
        if (hit) chooseAddPosition(hit.dataset.noteId || hit.dataset.tabNote);
        else chooseBlankAddPosition(event);
    });
    document.addEventListener('keydown', event => {
        if (event.target.matches('input, select, textarea')) return;
        const modifier = event.ctrlKey || event.metaKey;
        if (modifier && event.key.toLowerCase() === 'z') {
            event.preventDefault();
            safe(() => command({type: event.shiftKey ? 'redo' : 'undo'}));
        } else if (modifier && event.key.toLowerCase() === 'y') {
            event.preventDefault();
            safe(() => command({type: 'redo'}));
        } else if (event.key === 'Escape') {
            setAddMode(false);
        }
    });

    function initialize(event) {
        data = event.detail.data;
        osmd = event.detail.osmd;
        renderHistory({
            undo: root.dataset.commandUndo === 'true' ? [true] : [],
            redo: root.dataset.commandRedo === 'true' ? [true] : [],
        });
        decorateScore();
        window.tabEditor?.decorate();
        render();
    }
    window.addEventListener('score-editor-ready', initialize, {once: true});
    if (window.scorePlayer) initialize({detail: {data, osmd: window.scorePlayer.osmd}});
    window.scoreEditor = {
        select,
        command,
        chooseAddPosition,
        startDurationDrag,
        isAddMode: () => addMode,
        getStateToken: () => stateToken,
    };
})();
