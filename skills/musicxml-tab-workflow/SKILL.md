---
name: musicxml-tab-workflow
description: MusicXMLの解析、音符・コード・メロディー編集、ギター運指、TAB生成、MusicXML出力を変更またはレビューするときに使う。
---

# MusicXMLからTABまでの開発手順

## 使用する場面

次の処理を変更・調査するときに使用する。

- MusicXMLの読み込み
- 音符の開始位置・音価・声部・譜表・小節の処理
- コード進行の解析・編集・推定
- メロディーの選択
- ギター運指、カポ、弦・フレット候補
- ベース・伴奏の追加
- TAB、五線譜、MusicXML、PDFの出力

CSSだけの変更や、音楽データに関係しない単純な画面修正には使用しない。

## 最初に確認するもの

変更内容に応じて、必要なファイルだけ確認する。

- 全体仕様: `README.md`
- Flaskの入口と画面遷移: `app.py`
- MusicXML解析: `guitar_tab/score/musicxml_parser.py`
- コード処理: `guitar_tab/score/chord_progression.py`, `guitar_tab/score/chord_estimation.py`
- メロディー処理: `guitar_tab/score/melody.py`
- 運指処理: `guitar_tab/guitar/fingering.py`, `guitar_tab/guitar/fingering_optimization.py`
- 編曲処理: `guitar_tab/guitar/arrangement.py`, `guitar_tab/guitar/solo_guitar_pipeline.py`
- 出力処理: `guitar_tab/output/score_export.py`, `guitar_tab/score/score_preview.py`
- 対応する `tests/test_*.py`

## 変更前の確認

変更が次のどの段階に属するかを明確にする。

1. MusicXMLの読み込み
2. 中間データの生成
3. コード・メロディーの編集
4. 編曲・運指
5. 画面表示
6. MusicXML・PDF出力

中間データの意味を変更する場合は、そのデータを利用する後続処理とテストも確認する。

## 必ず守るデータ条件

- 音楽上の時間、開始位置、音価は `Fraction` で扱う。
- ドメインロジックで浮動小数点数に変換しない。
- 休符による時間の空白を詰めない。
- 元のMusicXML音符を直接変更しない。
- メロディー選択や運指固定は、元データと別の状態として管理する。
- `note_id` の安定性を壊さない。
- 音域外の音を別の音へ黙って変更しない。
- 実音、五線譜表示用音高、TABの弦・フレットを混同しない。
- 未対応のコードや記譜を黙って近似変換しない。
- XMLの外部DTD、外部エンティティ、外部参照を許可しない。

## 実装方針

- 既存のデータモデルを優先して利用する。
- Flaskのルートに複雑な音楽計算を追加しない。
- 新しい処理は、可能な限り独立した関数または既存のドメインモジュールに置く。
- 音符を削除・変更する処理では、元データと編集状態の境界を確認する。
- 仕様変更と大規模なリファクタリングを同じ変更に混ぜない。

## テスト

変更内容に応じて、まず対象テストを実行する。

```bash
.venv/bin/python -m pytest -q tests/test_musicxml_parser.py
.venv/bin/python -m pytest -q tests/test_chord_progression.py
.venv/bin/python -m pytest -q tests/test_fingering.py
.venv/bin/python -m pytest -q tests/test_solo_guitar_pipeline.py
```

その後、全体テストを実行する。

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
git diff --check
```

MusicXML出力や再生処理を変更した場合は、必要に応じて次も実行する。

```bash
node tests/score_player.test.cjs
.venv/bin/python tests/browser_export.py
```

## 完了条件

最終報告には、変更した処理段階、変更ファイル、音楽データへの影響、実行したテスト、未実行の確認を含める。
