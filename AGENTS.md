# Guitar Tab App 開発ルール

## プロジェクト概要

- Flask製のギターTAB作成・ソロギター編曲アプリ。
- Python 3.11以上を使用する。
- 起動方法と仕様の詳細は `README.md` を確認する。
- 責務の分割と依存関係の概要は `ARCHITECTURE.md` を確認する。
- アプリの入口は `app.py`。
- 実装コードは `guitar_tab/` 以下に責務別に配置する。ルート直下の同名 `.py` は互換import用であり、機能追加はそこへ実装しない。
- 音楽データの処理は、できるだけ各ドメインモジュールに置き、Flaskのルート処理に複雑なロジックを追加しない。

## 音楽データの不変条件

- 楽譜上の時間、開始位置、音価は内部では `fractions.Fraction` で扱う。
- ドメインロジックで浮動小数点数に変換しない。
- 休符による時間の空白を詰めない。
- MusicXMLから読み込んだ元の音符情報は変更しない。
- メロディー選択、運指固定、コード編集などの編集状態は、元データとは別の状態として保持する。
- `note_id` は同じ楽譜を再解析しても安定するようにする。
- ギターの音域外の音を別の音へ黙って変更しない。TAB上の未変換表示や警告で利用者に知らせる。
- 実音、五線譜表示用音高、TABの弦・フレットを混同しない。
- タイミング、タイ、声部、譜表、小節番号を変更する場合は、対応するテストを追加または更新する。

## MusicXMLの安全性と対応範囲

- アップロードされたMusicXMLをサーバー上に保存しない。
- 2 MiBを超える入力を受け付けない。
- 外部DTD、外部エンティティ、外部参照を許可しない。
- 未対応形式や解釈できない記譜を、勝手に近い形式へ変換しない。
- 未対応のコード記号は元の情報を保持し、警告または理由を表示する。

## Web画面の変更

- Flaskのルート、Jinjaテンプレート、JavaScript、CSSの変更は、既存の画面遷移とフォーム送信を壊さない。
- エラーは利用者に日本語で理由を表示する。
- 入力値をHTMLへ表示する場合は、必ずエスケープされる経路を使う。
- JavaScriptで状態を変更した場合は、必要に応じて `tests/browser_*.py` または `tests/score_player.test.cjs` を更新する。

## 実装方針

- 既存のデータモデルやJSON形式を、理由なく変更しない。
- 大規模なリファクタリングと機能変更を同じ変更に混ぜない。
- 新しい仕様や挙動を追加する場合は、対応するテストを書く。
- 秘密鍵や認証情報をソースコードへハードコードしない。
- 外部APIや外部AIを、既存仕様にない形で追加しない。

## テストと確認

通常の変更後は次を実行する。

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
git diff --check
```

JavaScriptの再生処理を変更した場合は、Node.jsが利用可能なら次も実行する。

```bash
node tests/score_player.test.cjs
```

画面操作、印刷、エクスポートを変更した場合は、必要に応じて対象のブラウザテストを実行する。

```bash
.venv/bin/python tests/browser_fingering.py
.venv/bin/python tests/browser_tab_editor.py
.venv/bin/python tests/browser_arrangement.py
.venv/bin/python tests/browser_project.py
.venv/bin/python tests/browser_export.py
```

ブラウザやPlaywrightが利用できない場合は、成功扱いにせず未実行として報告する。

## 作業報告

最終報告では、次の内容を簡潔に示す。

- 変更したファイル
- 変更内容
- 実行したテスト
- 未実行の確認とその理由
