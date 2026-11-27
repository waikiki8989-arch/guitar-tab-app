# Guitar Tab App

Flaskで動くギターTAB作成・ソロギター編曲アプリです。

- コード・フレット入力からTABを生成
- MusicXMLの読み込み、音符・コード・メロディーの編集
- PDFのOMR認識結果からTABを生成
- ギター運指、カポ、ベース・伴奏の編集
- 五線譜・TABの表示、再生、印刷
- プロジェクトJSONの保存・再読み込み
- MusicXMLの出力

アプリ全体の責務とファイル構成は [ARCHITECTURE.md](ARCHITECTURE.md) を参照してください。
開発ルールは [AGENTS.md](AGENTS.md)、スキルの手順は `skills/` を参照してください。

## 起動

Python 3.11以上を使用します。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

ブラウザで `http://127.0.0.1:5000` を開きます。

## 主な使い方

### MusicXMLからTABを作る

1. `.musicxml` または `.xml` を読み込む。
2. 音符を確認し、メロディーを選択・確定する。
3. 必要に応じてコード進行を編集する。
4. 運指、カポ、ベース、伴奏を調整する。
5. 五線譜・TABを確認し、保存・印刷・MusicXML出力を行う。

### PDFからTABを作る

1. PDFを読み込む。
2. 対象ページを選択する。
3. OMRで楽譜を認識する。
4. 変換モード、カポ、最大フレットなどを指定する。
5. 認識結果と未変換音・警告を確認する。

## 対応範囲と重要な仕様

- MusicXMLは非圧縮の `score-partwise` 形式に対応する。
- MusicXMLの入力上限は2 MiB。
- `.mxl`、PDF、画像、`score-timewise` はMusicXML入力として扱わない。
- 外部DTD、外部エンティティ、外部参照は許可しない。
- アップロードされたMusicXMLはサーバー上に保存しない。
- 音楽上の時間、開始位置、音価は `Fraction` で正確に保持する。
- 休符による時間の空白を詰めない。
- 元の音符情報を直接変更しない。
- `note_id` は同じ楽譜の再解析でも安定させる。
- 音域外の音を別の音へ黙って変更せず、TABの `×` と警告で示す。
- 未対応のコードや記譜は、可能な限り元情報と警告を保持する。
- 反復は展開せず、読み込んだ記譜順を使用する。

## コード・メロディー・運指

対応するコード記号の例：

```text
C       Am       G7       CM7       Dm7
Bdim    Caug     Dsus4    F#m7/C#   N.C.
```

コード候補の推定はルールベースで行い、調性や高度な和声解析は行いません。

運指では、次の情報を分けて扱います。

- 元の音高
- ギター実音
- 五線譜表示用音高
- TABの弦・フレット
- カポ後の表示フレットと物理フレット

## 保存と出力

プロジェクトJSONには、音符選択、コード、運指、編曲、出力設定などを保存できます。
保存済みプロジェクトは、元のMusicXMLがなくても編集を再開できます。

MusicXML出力では、五線譜とTAB、コード、休符、付点、三連符、タイなどを可能な範囲で保持します。
対応できないリズムや記譜は、出力前に警告またはエラーとして表示します。

作業再開には、出力したMusicXMLではなくプロジェクトJSONを使用してください。

## テスト

通常の確認：

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
git diff --check
```

再生JavaScriptの確認（Node.jsがある環境）：

```bash
node tests/score_player.test.cjs
```

画面操作の確認にはPlaywrightとChromiumが必要です。

```bash
.venv/bin/python tests/browser_fingering.py
.venv/bin/python tests/browser_tab_editor.py
.venv/bin/python tests/browser_arrangement.py
.venv/bin/python tests/browser_project.py
.venv/bin/python tests/browser_export.py
```

Playwrightの追加インストール方法や、MuseScore・MusicXMLスキーマを使った実機検証は、必要なときに各テストと履歴を確認してください。

## 開発用ファイル

| ファイル | 内容 |
|---|---|
| `ARCHITECTURE.md` | アプリ全体の責務と依存関係 |
| `AGENTS.md` | リポジトリ固有の開発ルール |
| `guitar_tab/` | 責務別に整理した実装コード |
| ルート直下の各 `.py` | 既存importを維持するための互換ラッパー |
| `skills/` | 作業別のCodexスキル |
| `tests/fixtures/` | MusicXMLのテストデータ |
| `tests/test_*.py` | Pythonの単体・画面テスト |
| `tests/browser_*.py` | Playwrightの画面操作テスト |
| `tests/score_player.test.cjs` | 再生JavaScriptのテスト |
