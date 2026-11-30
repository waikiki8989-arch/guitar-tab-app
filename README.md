# Guitar Tab App

Flaskで動作する、ギターTAB作成・ソロギター編曲アプリです。
MusicXMLやPDFの楽譜を読み込み、五線譜とTABを確認しながら音符・コード・運指を編集できます。

## 主な機能

- MusicXMLの読み込み・編集・出力
- PDF楽譜のOMR認識結果からTABを作成
- 五線譜とTABの表示、リズム位置の同期
- 音符の開始位置、音価、付点、休符、タイの編集
- タイを反映した音声再生
- ギターの弦・フレット、運指、カポの編集
- ベース・伴奏・コード進行の編集
- 印刷、PDF出力、プロジェクトJSONの保存・再読み込み

構成と責務の詳細は [ARCHITECTURE.md](ARCHITECTURE.md)、開発ルールは [AGENTS.md](AGENTS.md) を参照してください。

## 起動方法

Python 3.11以上が必要です。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

起動後、ブラウザで `http://127.0.0.1:5000` を開きます。

## 基本的な使い方

### MusicXMLからTABを作成する

1. `.musicxml` または `.xml` を読み込む。
2. メロディー、コード、運指、カポを確認・編集する。
3. 五線譜とTABのリズムが一致していることを確認する。
4. 音価、休符、付点、タイを必要に応じて編集する。
5. 再生、印刷、MusicXML出力、プロジェクト保存を行う。

### PDFからTABを作成する

1. PDFを読み込む。
2. 対象ページを選択してOMR認識を実行する。
3. 変換モード、カポ、最大フレットなどを指定する。
4. 認識結果、未変換音、警告を確認して編集する。

## 音楽データの仕様

- 時間、開始位置、音価は `Fraction` で正確に扱う。
- 休符による時間の空白を詰めない。
- MusicXMLの元データと編集状態を分けて管理する。
- `note_id` は同じ楽譜を再解析しても安定させる。
- 五線譜の音高、ギターの実音、TABの弦・フレットを区別する。
- ギターの音域外の音は別の音に変更せず、TABの `×` と警告で示す。
- タイでつながった音符は、再生時に1つの連続した音として扱い、途中で再アタックしない。
- 五線譜とTABは、音符の開始位置と経過時間に基づいて配置する。

## MusicXMLの安全性と対応範囲

- 対応形式は非圧縮の `score-partwise` MusicXML。
- 入力サイズは2 MiB以下。
- `.mxl`、PDF、画像、`score-timewise` はMusicXML入力として扱わない。
- 外部DTD、外部エンティティ、外部参照は許可しない。
- アップロードされたMusicXMLはサーバーに保存しない。
- 未対応のコードや記譜は、可能な限り元情報と警告を保持する。
- 反復は展開せず、読み込んだ記譜順を使用する。

## 保存と出力

プロジェクトJSONには、音符選択、コード、運指、編曲、出力設定などを保存します。
保存済みプロジェクトは、元のMusicXMLがなくても編集を再開できます。

MusicXML出力では、五線譜・TAB、コード、休符、付点、三連符、タイなどを可能な範囲で保持します。
対応できないリズムや記譜は、警告またはエラーとして表示します。

編集の再開には、出力したMusicXMLではなくプロジェクトJSONを使用してください。

## テスト

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
git diff --check
```

Node.jsが利用できる場合は、再生JavaScriptのテストも実行します。

```bash
node tests/score_player.test.cjs
```

画面操作テストにはPlaywrightとChromiumが必要です。

```bash
.venv/bin/python tests/browser_fingering.py
.venv/bin/python tests/browser_tab_editor.py
.venv/bin/python tests/browser_arrangement.py
.venv/bin/python tests/browser_project.py
.venv/bin/python tests/browser_export.py
.venv/bin/python tests/browser_dedicated_tab_editor.py
```

## 主要ファイル

| ファイル・ディレクトリ | 内容 |
|---|---|
| `app.py` | Flaskアプリの入口 |
| `guitar_tab/` | 音楽データ、編集、編曲、出力の実装 |
| `templates/` | Flask/Jinjaテンプレート |
| `static/` | JavaScript、CSS、音声再生、楽譜表示 |
| `tests/test_*.py` | Pythonテスト |
| `tests/browser_*.py` | Playwright画面テスト |
| `tests/score_player.test.cjs` | 再生JavaScriptのテスト |
| `tests/fixtures/` | MusicXMLなどのテストデータ |
| `ARCHITECTURE.md` | アプリの構成と依存関係 |
| `AGENTS.md` | リポジトリ固有の開発ルール |
