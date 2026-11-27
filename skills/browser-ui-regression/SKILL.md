---
name: browser-ui-regression
description: Flask画面、Jinjaテンプレート、JavaScript、TAB編集、再生、印刷、PDF・MusicXML出力のUI変更を検証するときに使う。
---

# ブラウザUI回帰確認

## 使用する場面

次の変更で使用する。

- `templates/` の変更
- `static/` のJavaScript・CSS変更
- `app.py` の画面遷移やフォーム変更
- TAB編集・運指固定
- Undo/Redo
- 楽譜再生
- 印刷プレビュー
- PDF・MusicXML出力

純粋な音楽計算だけの変更では使用しない。

## 変更前の確認

1. 変更した画面を特定する。
2. 対応する `tests/browser_*.py` を確認する。
3. JavaScriptの状態管理に関係する場合は、`tests/score_player.test.cjs` も確認する。
4. 既存のボタン名、フォーム名、DOM ID、データ属性を不用意に変更しない。

## 実装時の確認

- Flaskのフォーム送信後に、選択状態やエラー状態が意図せず消えないようにする。
- HTMLへ表示する入力値はエスケープする。
- 再生中の速度変更、停止、再開、Undo/Redoの状態を確認する。
- TABと五線譜の時間位置・選択状態を一致させる。
- PDFやMusicXMLは生成成功だけでなく、音高・開始位置・音価も確認する。

## テスト

対象に近いテストを先に実行する。

```bash
.venv/bin/python tests/browser_tab_editor.py
.venv/bin/python tests/browser_fingering.py
.venv/bin/python tests/browser_project.py
.venv/bin/python tests/browser_export.py
```

再生処理を変更した場合は次も実行する。

```bash
node tests/score_player.test.cjs
```

PlaywrightやChromiumが利用できない場合は、成功扱いにせず未実行として報告する。

## 完了条件

最終報告には、対象画面、確認した操作、実行したブラウザテスト、コンソールエラーや画面エラーの有無、未実行の確認を含める。
