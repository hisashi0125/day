# iPhone ショートカットアプリ 連携ガイド

## 概要

このAPIサーバーをローカルまたはクラウドで起動し、
iPhoneの「ショートカット」アプリから HTTP リクエストを送ることで
カレンダーイベントを一括登録・取得できます。

---

## サーバー起動

```bash
pip install -r requirements.txt
python app.py
# → http://0.0.0.0:5000 で起動
```

外部（iPhone）からアクセスするには ngrok 等でトンネルするか、
クラウド（Render, Railway, Fly.io 等）にデプロイしてください。

```bash
# ngrok の例
ngrok http 5000
# → https://xxxx.ngrok.io が iPhone からのアクセス URL になる
```

---

## ショートカット レシピ集

### 1. 今日の予定を通知する（朝のルーティン）

| ステップ | アクション |
|----------|-----------|
| 1 | **「URLの内容を取得」** → `GET https://your-server/events/today` |
| 2 | **「辞書の値を取得」** → キー `summary` |
| 3 | **「通知を表示」** → 取得した値をタイトルに設定 |

---

### 2. 今日の予定をサーバーに登録する

| ステップ | アクション |
|----------|-----------|
| 1 | **「テキストを入力」** → 予定タイトルを入力 |
| 2 | **「URLの内容を取得」** → 下記設定 |

**「URLの内容を取得」の設定:**
- URL: `https://your-server/events/from-shortcut`
- メソッド: `POST`
- ヘッダー: `Content-Type: application/json`
- リクエストボディ（JSON）:

```json
{
  "title": "[ステップ1の入力値]",
  "date":  "[現在の日付 → YYYY-MM-DD 形式]",
  "start": "09:00",
  "end":   "10:00"
}
```

---

### 3. 複数日に予定を一括登録する

**「URLの内容を取得」の設定:**
- URL: `https://your-server/events/bulk`
- メソッド: `POST`
- リクエストボディ（JSON）:

```json
{
  "dates":    ["2026-03-10", "2026-03-11", "2026-03-12"],
  "title":    "定例ミーティング",
  "start":    "10:00",
  "end":      "11:00",
  "category": "meeting",
  "color":    "#1a73e8",
  "note":     "毎週火曜 定例"
}
```

レスポンスの `created` に登録件数が返ります。

---

### 4. Siri から音声で登録する

1. ショートカットに「Siri から実行」を追加
2. 「テキストを入力」でタイトルを受け取る（または Siri の音声入力を使用）
3. 上記レシピ2と組み合わせてリクエスト送信

---

## API エンドポイント一覧

| メソッド | パス | 説明 |
|----------|------|------|
| GET | `/` | サービス情報 |
| GET | `/events` | イベント一覧（`?from=&to=&category=` でフィルタ） |
| GET | `/events/today` | 今日のイベント＋サマリ |
| POST | `/events/bulk` | 複数日に一括登録 |
| POST | `/events/from-shortcut` | ショートカット向け簡易登録 |
| GET | `/events/<id>` | 特定イベント取得 |
| DELETE | `/events/<id>` | イベント削除 |
