/* Interactive 6-string fretboard with pending selection and server validation. */
(() => {
    const root = document.getElementById('fretboard-editor');
    if (!root) return;
    let data = JSON.parse(document.getElementById('score-preview-data')?.textContent || 'null');
    let selected = root.dataset.selectedNote || null;
    let pending = null;
    const maxFret = Math.min(24, Math.max(0, Number(root.dataset.maxFret || 24)));
    const $ = id => document.getElementById(id);
    const positionKey = position => `${position[0]}:${position[1]}`;
    const currentNote = () => (data?.note_map || []).find(note => note.note_id === selected);
    const positionList = (note, field) => new Set((note?.[field] || []).map(positionKey));
    const measure = number => data?.measures?.find(item => String(item.number) === String(number));

    function render() {
        const note = currentNote();
        $('fretboard-empty').hidden = Boolean(note);
        $('fretboard-fields').hidden = !note;
        if (!note) return;
        const valid = positionList(note, 'all_positions');
        const recommended = positionList(note, 'recommended_positions');
        const actual = note.string == null ? null : `${note.string}:${note.fret}`;
        const chosen = pending ? positionKey(pending) : actual;
        $('fretboard-note-label').textContent = `${note.role === 'melody' ? 'メロディー' : note.role === 'bass' ? 'ベース' : '伴奏'}・${note.pitch || ''}・小節${note.measure}・開始${note.start}`;
        $('fretboard-unlock').disabled = note.role !== 'melody' || !note.locked;
        const grid = $('fretboard-grid');
        grid.replaceChildren();
        grid.style.setProperty('--fret-count', String(maxFret + 1));
        const corner = document.createElement('span');
        corner.className = 'fretboard-corner';
        corner.textContent = '弦\\フレット';
        grid.appendChild(corner);
        for (let fret = 0; fret <= maxFret; fret++) {
            const label = document.createElement('span');
            label.className = 'fretboard-fret-label';
            label.textContent = String(fret);
            grid.appendChild(label);
        }
        for (let string = 1; string <= 6; string++) {
            const label = document.createElement('span');
            label.className = 'fretboard-string-label';
            label.textContent = `${string}弦`;
            grid.appendChild(label);
            for (let fret = 0; fret <= maxFret; fret++) {
                const key = `${string}:${fret}`;
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'fretboard-cell';
                button.textContent = String(fret);
                button.disabled = !valid.has(key);
                button.classList.toggle('valid', valid.has(key));
                button.classList.toggle('recommended', recommended.has(key));
                button.classList.toggle('current', key === actual);
                button.classList.toggle('pending', key === chosen && key !== actual);
                button.setAttribute('aria-label', `${string}弦${fret}フレット${valid.has(key) ? 'を仮選択' : '（無効）'}`);
                button.addEventListener('click', () => {
                    pending = [string, fret];
                    $('fretboard-status').textContent = '仮選択中です。「仮選択を適用・固定」で確定してください。';
                    render();
                });
                grid.appendChild(button);
            }
        }
    }

    function selectNote(noteId) {
        if (!(data?.note_map || []).some(note => note.note_id === noteId)) return;
        selected = noteId;
        pending = null;
        window.scoreEditor?.select(noteId);
        render();
    }

    async function apply() {
        const note = currentNote();
        if (!note || !pending) return;
        if (!window.scoreEditor?.command) throw new Error('楽譜編集の準備ができていません。');
        if (note.role === 'melody') {
            await window.scoreEditor.command({type: 'set_position', note_id: note.note_id, position: pending, lock: true});
        } else {
            const owner = measure(note.measure);
            await window.scoreEditor.command({
                type: 'update_arrangement_note', note_id: note.note_id, role: note.role,
                measure_id: owner?.measure_id, offset: String(note.start - (owner?.start || 0)),
                duration: note.duration, string: pending[0], fret: pending[1],
            });
        }
        pending = null;
        $('fretboard-status').textContent = '弦・フレットを適用しました。';
    }

    async function unlock() {
        const note = currentNote();
        if (!note || note.role !== 'melody') return;
        await window.scoreEditor.command({type: 'unlock_position', note_id: note.note_id});
        $('fretboard-status').textContent = '固定を解除しました。';
    }

    $('fretboard-apply').addEventListener('click', () => apply().catch(error => { $('fretboard-status').textContent = error.message; }));
    $('fretboard-unlock').addEventListener('click', () => unlock().catch(error => { $('fretboard-status').textContent = error.message; }));
    window.addEventListener('score-state-changed', event => {
        data = event.detail.data;
        if (selected && !(data?.note_map || []).some(note => note.note_id === selected)) selected = null;
        render();
    });
    render();
    window.fretboardEditor = {selectNote, setData(next) { data = next; render(); }};
})();
