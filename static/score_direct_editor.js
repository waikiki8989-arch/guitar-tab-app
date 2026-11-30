/* Direct score-side editing for chord symbols and added bass/accompaniment notes. */
(() => {
    const root = document.querySelector('#score-direct-editor');
    if (!root) return;

    let data = JSON.parse(document.getElementById('score-preview-data')?.textContent || 'null');
    let selectedChord = '';
    let selectedArrangement = null;
    let chordAddMode = false;
    let arrangementAddMode = false;
    const $ = id => document.getElementById(id);

    function chordMap() { return data?.chord_map || []; }
    function arrangementMap() {
        return (data?.note_map || []).filter(note => note.role === 'bass' || note.role === 'accompaniment');
    }
    function chord(id) { return chordMap().find(item => item.event_id === id); }
    function arrangementNote(id) { return arrangementMap().find(item => item.note_id === id); }

    function renderChordStrip() {
        const strip = $('score-chord-strip');
        if (!strip) return;
        strip.replaceChildren();
        const add = document.createElement('button');
        add.type = 'button';
        add.className = 'score-chord-chip score-chord-add';
        add.textContent = '＋コードを追加';
        add.addEventListener('click', () => {
            chordAddMode = !chordAddMode;
            selectedChord = '';
            renderChordForm();
            add.classList.toggle('selected', chordAddMode);
            $('direct-chord-status').textContent = chordAddMode ? '楽譜上の位置をクリックしてください。' : '';
        });
        strip.appendChild(add);
        if (!chordMap().length) {
            const empty = document.createElement('span');
            empty.className = 'score-chord-empty';
            empty.textContent = 'コード未設定';
            strip.appendChild(empty);
            return;
        }
        chordMap().forEach(item => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'score-chord-chip';
            button.classList.toggle('selected', item.event_id === selectedChord);
            button.textContent = item.name;
            button.title = `小節${item.measure}・開始${item.offset}`;
            button.dataset.chordId = item.event_id;
            button.addEventListener('click', () => selectChord(item.event_id));
            strip.appendChild(button);
        });
    }

    function renderChordForm() {
        const select = $('direct-chord-id');
        if (!select) return;
        const current = chord(selectedChord);
        select.replaceChildren();
        const fresh = document.createElement('option');
        fresh.value = '';
        fresh.textContent = '新しいコード';
        select.appendChild(fresh);
        chordMap().forEach(item => {
            const option = document.createElement('option');
            option.value = item.event_id;
            option.textContent = `小節${item.measure}・${item.offset}拍：${item.name}`;
            option.selected = item.event_id === selectedChord;
            select.appendChild(option);
        });
        $('direct-chord-name').value = current?.name || '';
        $('direct-chord-offset').value = current?.offset || '0';
        $('direct-chord-delete').disabled = !current;
        if (current) $('direct-chord-measure').value = measureId(current.measure);
    }

    function measureId(number) {
        const options = [...$('direct-chord-measure').options];
        const found = options.find(option => option.textContent.startsWith(`小節${number}（`));
        return found?.value || options[0]?.value || '';
    }

    function renderArrangementForm() {
        if (!$('direct-arrangement-empty')) return;
        const current = arrangementNote(selectedArrangement);
        $('direct-arrangement-empty').hidden = Boolean(current);
        $('direct-arrangement-delete').disabled = !current;
        $('direct-arrangement-label').textContent = current
            ? `${current.role === 'bass' ? 'ベース' : '伴奏'}・${current.pitch || ''}・小節${current.measure}`
            : '新しいベース・伴奏音';
        if (!current) return;
        
        
        
        $('direct-arrangement-role').value = current.role;
        $('direct-arrangement-measure').value = measureId(current.measure);
        const measureStart = data?.measures?.find(measure => String(measure.number) === String(current.measure))?.start || 0;
        $('direct-arrangement-offset').value = String(current.start - measureStart);
        $('direct-arrangement-duration').value = String(current.duration);
        $('direct-arrangement-string').value = String(current.string ?? 6);
        $('direct-arrangement-fret').value = String(current.fret ?? 0);
    }

    function selectChord(id) {
        selectedChord = id || '';
        renderChordForm();
        renderChordStrip();
        document.querySelector('[data-direct-tab="chord"]')?.click();
        $('direct-chord-name').focus();
    }

    function selectArrangement(id) {
        selectedArrangement = id;
        window.fretboardEditor?.selectNote(id);
        renderArrangementForm();
        document.querySelector('[data-direct-tab="arrangement"]')?.click();
    }

    function positionFromEvent(event) {
        const hits = [...document.querySelectorAll('.tab-hit, .score-note-hit')];
        if (!hits.length) return null;
        const nearest = hits.reduce((best, hit) => {
            const box = hit.getBoundingClientRect();
            const distance = Math.hypot(event.clientX - (box.left + box.width / 2),
                event.clientY - (box.top + box.height / 2));
            return !best || distance < best.distance ? {hit, box, distance} : best;
        }, null);
        const anchor = Number(nearest.hit.dataset.start || 0);
        const raw = anchor + (event.clientX - (nearest.box.left + nearest.box.width / 2)) / 40;
        const start = Math.max(0, Math.min(Number(data?.end || 0), Math.round(raw * 4) / 4));
        const owner = data?.measures?.find(item => start >= Number(item.start) &&
            start < Number(item.end));
        return owner ? {owner, offset: start - Number(owner.start)} : null;
    }

    function selectScorePosition(noteId, event) {
        const current = (data?.note_map || []).find(note => note.note_id === noteId);
        const position = current ? (() => {
            const owner = data?.measures?.find(item => String(item.number) === String(current.measure));
            return owner ? {owner, offset: Number(current.start) - Number(owner.start)} : null;
        })() : positionFromEvent(event);
        if (!position) return;
        const {owner, offset} = position;
        if (chordAddMode) {
            selectedChord = '';
            $('direct-chord-measure').value = owner.measure_id || '';
            $('direct-chord-offset').value = String(offset);
            chordAddMode = false;
            renderChordStrip();
            renderChordForm();
            $('direct-chord-name').focus();
            $('direct-chord-status').textContent = '位置を設定しました。コード名を入力して反映してください。';
        }
        if (arrangementAddMode && $('direct-arrangement-measure')) {
            selectedArrangement = null;
            $('direct-arrangement-measure').value = owner.measure_id || '';
            $('direct-arrangement-offset').value = String(offset);
            arrangementAddMode = false;
            document.querySelector('[data-direct-tab="arrangement"]')?.click();
            $('direct-arrangement-status').textContent = '位置を設定しました。伴奏音の設定を入力して追加してください。';
        }
    }

    async function command(value) {
        if (!window.scoreEditor?.command) throw new Error('楽譜編集の準備ができていません。');
        return window.scoreEditor.command(value);
    }

    function safe(action) {
        return action().catch(error => {
            const status = $('direct-arrangement-status')?.offsetParent !== null
                ? $('direct-arrangement-status') : $('direct-chord-status');
            if (status) status.textContent = error.message;
        });
    }

    function updateFromState(detail) {
        data = detail.data;
        if (selectedChord && !chord(selectedChord)) selectedChord = '';
        if (selectedArrangement && !arrangementNote(selectedArrangement)) selectedArrangement = null;
        renderChordStrip();
        renderChordForm();
        renderArrangementForm();
    }

    $('direct-chord-id').addEventListener('change', event => selectChord(event.target.value));
    $('direct-chord-save').addEventListener('click', () => safe(async () => {
        await command({
            type: 'set_chord', event_id: selectedChord,
            name: $('direct-chord-name').value,
            measure_id: $('direct-chord-measure').value,
            offset: $('direct-chord-offset').value,
        });
        $('direct-chord-status').textContent = 'コードを反映しました。';
    }));
    $('direct-chord-delete').addEventListener('click', () => safe(async () => {
        await command({type: 'delete_chord', event_id: selectedChord});
        selectedChord = '';
    }));
    $('direct-arrangement-save')?.addEventListener('click', () => safe(async () => {
        const current = arrangementNote(selectedArrangement);
        await command({
            type: current ? 'update_arrangement_note' : 'add_arrangement_note',
            note_id: current?.note_id,
            role: $('direct-arrangement-role').value,
            measure_id: $('direct-arrangement-measure').value,
            offset: $('direct-arrangement-offset').value,
            duration: $('direct-arrangement-duration').value,
            string: Number($('direct-arrangement-string').value),
            fret: Number($('direct-arrangement-fret').value),
        });
        $('direct-arrangement-status').textContent = '伴奏音を反映しました。';
    }));
    $('direct-arrangement-delete')?.addEventListener('click', () => safe(async () => {
        await command({type: 'delete_arrangement_note', note_id: selectedArrangement});
        selectedArrangement = null;
    }));
    $('direct-chord-add-mode').addEventListener('click', () => {
        chordAddMode = !chordAddMode;
        $('direct-chord-status').textContent = chordAddMode ? '楽譜上の位置をクリックしてください。' : '';
    });
    $('direct-arrangement-add-mode')?.addEventListener('click', () => {
        arrangementAddMode = !arrangementAddMode;
        document.querySelector('[data-direct-tab="arrangement"]')?.click();
        $('direct-arrangement-status').textContent = arrangementAddMode ? '楽譜上の位置をクリックしてください。' : '';
    });

    document.querySelectorAll('[data-direct-tab]').forEach(button => button.addEventListener('click', () => {
        document.querySelectorAll('[data-direct-tab]').forEach(item => {
            const active = item === button;
            item.classList.toggle('active', active);
            item.setAttribute('aria-selected', String(active));
        });
        document.querySelectorAll('[data-direct-panel]').forEach(panel => {
            panel.hidden = panel.dataset.directPanel !== button.dataset.directTab;
        });
    }));

    document.addEventListener('click', event => {
        const hit = event.target.closest('.tab-hit, .score-note-hit');
        const noteId = hit?.dataset.tabNote || hit?.dataset.noteId;
        if (chordAddMode || arrangementAddMode) selectScorePosition(noteId, event);
        if (!hit) return;
        if (hit.dataset.role === 'bass' || hit.dataset.role === 'accompaniment') selectArrangement(noteId);
    });
    document.addEventListener('keydown', event => {
        if (event.target.matches('input, select, textarea')) return;
        if (event.key.toLowerCase() === 'c') document.querySelector('[data-direct-tab="chord"]')?.click();
        if (event.key.toLowerCase() === 'b' && document.querySelector('[data-direct-tab="arrangement"]')) document.querySelector('[data-direct-tab="arrangement"]').click();
        if (event.key === 'Escape') { chordAddMode = false; arrangementAddMode = false; }
    });
    window.addEventListener('score-state-changed', event => updateFromState(event.detail));
    renderChordStrip();
    renderChordForm();
    renderArrangementForm();
    window.scoreDirectEditor = {
        selectChord, selectArrangement, selectScorePosition,
        isPositionAddMode: () => chordAddMode || arrangementAddMode,
    };
})();
