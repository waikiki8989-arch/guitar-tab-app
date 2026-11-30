# Guitar Tab App 構成ガイド

このファイルは、アプリ全体を大まかな責務ごとに把握するための案内図です。
細かい仕様や対応範囲は `README.md`、開発上の恒久的なルールは `AGENTS.md` を確認してください。

実装コードは `guitar_tab/` 以下に責務別に配置しています。ルート直下の同名 `.py` は、既存のimportを壊さないための互換ラッパーです。

```text
guitar_tab/
├── input/    MusicXML・PDF・OMR
├── score/    楽譜・コード・メロディー・表示
├── guitar/   ギター変換・運指・編曲・TAB生成
├── editor/   楽譜コマンド・TAB編集・編集履歴
├── output/   プロジェクト保存・MusicXML出力
└── web/      Web画面用の状態管理
```

## 全体の流れ

```text
入力
  │
  ├─ MusicXML
  ├─ PDF / OMR
  └─ コード・フレットの直接入力
  │
  ▼
楽譜解析・共通データ化
  │
  ▼
コード・メロディー編集
  │
  ▼
ギター編曲・運指・TAB化
  │
  ├─ 五線譜・TABプレビュー
  ├─ 再生
  ├─ TAB編集
  ├─ プロジェクト保存
  └─ MusicXML / 印刷出力
```

## 10の責務

### 1. Web入口

Flaskのルート、フォーム送信、画面状態の受け渡しを担当します。

- `app.py`
- `guitar_tab/web/score_state.py`

音楽計算の詳細をここに増やしすぎず、ドメインモジュールへ委譲します。

### 2. 入力

MusicXML、PDF、OMR画像を読み込みます。

- `guitar_tab/score/musicxml_parser.py`
- `guitar_tab/input/pdf_preview.py`
- `guitar_tab/input/pdf_recognition.py`
- `guitar_tab/input/omr.py`

入力ファイルのサイズ、形式、外部参照などもこの境界で検証します。

### 3. 楽譜データ

音符、開始位置、音価、休符、譜表、声部、小節、タイ、調号などを扱います。

- `guitar_tab/score/musicxml_parser.py`
- `guitar_tab/score/score_metadata.py`

時間は `Fraction` で保持し、元の音符情報を直接変更しません。

### 4. コード処理

コード名の解析、コード進行の編集、コード候補の推定を担当します。

- `guitar_tab/score/chord_progression.py`
- `guitar_tab/score/chord_estimation.py`

対応できないコードは、元情報と警告を保持します。

### 5. メロディー処理

表示条件による絞り込み、音符選択、選択状態の確定を担当します。

- `guitar_tab/score/melody.py`

元の音符一覧と、ユーザーが選んだ音符IDを分けて管理します。

### 6. ギター変換

ピアノ譜などの音高をギターの実音、弦、フレット候補へ変換します。

- `guitar_tab/guitar/piano_to_guitar.py`
- `guitar_tab/guitar/string_fret_candidates.py`
- `guitar_tab/guitar/capo_optimization.py`

音域外の音を黙って別の音へ変換せず、未変換状態と警告を残します。

### 7. 運指・編曲

メロディー、ベース、内声、伴奏をギターで演奏可能な形に配置します。

- `guitar_tab/guitar/fingering.py`
- `guitar_tab/guitar/fingering_optimization.py`
- `guitar_tab/guitar/arrangement.py`
- `guitar_tab/guitar/arrangement_score.py`
- `guitar_tab/guitar/solo_guitar_pipeline.py`
- `guitar_tab/guitar/pdf_to_tab_pipeline.py`

MusicXMLとPDFの入力は、最終的に共通のソロギターパイプラインへ合流します。

### 8. 楽譜編集コマンドとTAB編集

メイン楽譜編集の共通コマンド、弦・フレットの変更、運指固定、選択、Undo/Redo、TAB編集用ドキュメントを担当します。

- `guitar_tab/editor/score_commands.py`
- `guitar_tab/editor/tab_score.py`
- `guitar_tab/editor/tab_document.py`
- `POST /api/score/command`

音価・開始位置・タイ・音符分割・音符結合・運指・コード・伴奏音を、検証済みのコマンドとして処理します。
共通のUndo/Redo履歴は署名済みWeb編集状態に保持し、プロジェクトJSONには一時的な操作履歴を保存しません。

第三段階では、6弦×フレットのフレットボードを表示し、有効位置・おすすめ位置・仮選択・固定を同じ編集状態へ反映します。
第四段階では、コードチップとTAB上のベース・伴奏音を横型楽譜ワークスペースのインスペクタから直接選択します。
第五段階では、音価ドラッグ、楽譜上の追加位置指定、コード・伴奏音の追加位置指定、Undo/Redoなどのキーボード操作を提供します。
入力値は従来のフォームと同じ `POST /api/score/command` を通り、コード・伴奏音・リズム編集で共通の履歴を使います。

- `templates/score_direct_editor.html`
- `templates/fretboard_editor.html`
- `static/score_direct_editor.js`
- `static/fretboard_editor.js`
- `static/score_editor.js` のドラッグ・ショートカット処理
- `guitar_tab/score/score_preview.py` の `chord_map` / `note_map`
- `guitar_tab/editor/tab_document.py` の標準譜・TAB同期MusicXMLとBPM出力
- `templates/dedicated_tab_editor.html` / `static/dedicated_tab_editor.js` のTAB横表示・BPM編集・再生カーソル・ギター音試聴

### 9. 表示・再生

五線譜、TAB、プレビュー、再生カーソル、音声再生、印刷画面を担当します。

- `guitar_tab/score/score_preview.py`
- `static/score_player.js`
- `static/score_editor.js`
- `static/score_direct_editor.js`
- `static/tab_editor.js`
- `static/dedicated_tab_editor.js`
- `static/score_print.js`
- `static/score_print.css`
- `templates/`

表示用の変換を行っても、内部の正確な時間情報を失わないようにします。

### 10. 保存・出力

プロジェクトJSONの保存・再読み込み、MusicXML生成、印刷用データ生成を担当します。

- `guitar_tab/output/project.py`
- `guitar_tab/output/score_export.py`
- `guitar_tab/output/export_settings.py`

保存データにはバージョン、署名、入力値検証、後方互換性が関係します。

## データの境界

```text
入力ファイル
  ↓
ParsedScore / ScoreNote / ScoreMeasure
  ↓
MelodySelection / ChordProgression
  ↓
運指・編曲データ
  ↓
TABドキュメント / プレビュー / 出力XML
```

各段階では、前の段階の意味を勝手に変更しないでください。
新しい情報は、既存データを壊すのではなく、別の派生データとして追加します。

## リファクタリングの判断基準

### 分離してよいもの

- 複数画面で重複している状態変換
- Flaskのリクエスト処理に埋め込まれた純粋な音楽計算
- 入力検証とドメイン処理が混ざった処理
- 表示用データ生成と音楽データ生成が混ざった処理
- 同じデータ形式を複数箇所で組み立てる処理

### 一つにまとめるべきもの

- 音符の時間計算
- コード記号の解析
- 弦・フレット候補の計算
- プロジェクトJSONの検証
- TABドキュメントの検証

### 変更時の確認

1. どの責務の変更かを決める。
2. その責務のモジュールに実装する。
3. 後続の責務が受け取るデータ形式を確認する。
4. 対応する単体テストを実行する。
5. 全体テストを実行する。

## テストの対応

| 変更対象 | 主なテスト |
|---|---|
| MusicXML解析 | `tests/test_musicxml_parser.py` |
| コード処理 | `tests/test_chord_progression.py`, `tests/test_chord_estimation.py` |
| メロディー選択 | `tests/test_melody.py`, `tests/test_melody_app.py` |
| 運指・弦フレット | `tests/test_fingering.py`, `tests/test_fingering_optimization.py`, `tests/test_string_fret_candidates.py` |
| 編曲・TAB生成 | `tests/test_arrangement.py`, `tests/test_solo_guitar_pipeline.py`, `tests/test_tab_score.py` |
| 共通編集コマンド | `tests/test_score_commands.py`, `tests/test_score_command_app.py` |
| プロジェクト保存 | `tests/test_project.py`, `tests/test_project_app.py` |
| MusicXML出力 | `tests/test_score_export.py` |
| PDF・OMR | `tests/test_pdf_preview.py`, `tests/test_omr.py`, `tests/test_pdf_to_tab_pipeline.py` |
| ブラウザ操作 | `tests/browser_*.py` |
| 再生JavaScript | `tests/score_player.test.cjs` |

## 開発時の基本コマンド

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
git diff --check
```

このファイルは、機能仕様の詳細を複製するものではなく、コードの責務と依存の方向を理解するための地図です。
