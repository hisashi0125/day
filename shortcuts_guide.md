# iPhone ショートカットアプリ 連携ガイド v2

## 概要

Flask APIサーバーを起動し、iPhoneの「ショートカット」アプリからHTTPリクエストを送ることで
カレンダーイベントの一括登録・テンプレート管理・位置情報トリガー・リマインダー通知などを自動化できます。

---

## サーバー起動

```bash
pip install -r requirements.txt
python app.py
# → http://0.0.0.0:5000 で起動
```

外部（iPhone）からアクセスするには ngrok 等でトンネルしてください。

```bash
ngrok http 5000
# → https://xxxx.ngrok.io が iPhone からの URL になる
```

---

## 機能一覧

| カテゴリ | エンドポイント | 説明 |
|----------|---------------|------|
| イベント | `GET /events` | 一覧取得（`?from=&to=&category=`） |
| | `GET /events/today` | 今日の予定＋サマリ |
| | `POST /events/bulk` | 複数日に一括登録 |
| | `POST /events/from-shortcut` | ショートカット向け簡易登録 |
| | `DELETE /events/<id>` | 削除 |
| テンプレート | `GET /templates` | テンプレート一覧 |
| | `POST /templates` | テンプレート作成 |
| | `POST /templates/<id>/apply` | テンプレートを日付群に適用 |
| | `DELETE /templates/<id>` | テンプレート削除 |
| リマインダー | `GET /reminders/pending` | 未配信通知を取得 |
| | `POST /reminders/<event_id>/ack` | 配信済みにマーク |
| 位置情報 | `POST /location/trigger` | 現在地でルール評価 |
| | `GET /location/rules` | ルール一覧 |
| | `POST /location/rules` | ルール登録 |
| | `DELETE /location/rules/<id>` | ルール削除 |
| Webhook | `POST /webhook/slack` | Slack Slash Command 受信 |
| | `POST /webhook/generic` | Zapier / IFTTT 等の汎用受信 |

---

## ショートカット レシピ集

### 1. 今日の予定を朝に通知する

1. **「URLの内容を取得」** → `GET https://your-server/events/today`
2. **「辞書の値を取得」** → キー `summary`
3. **「通知を表示」** → 取得した値をメッセージに設定

---

### 2. 定型文テンプレートを使って一括登録する

#### テンプレートを事前に登録（一度だけ）

```
POST /templates
{
  "name":             "週次定例",
  "title":            "週次定例ミーティング",
  "start":            "10:00",
  "end":              "11:00",
  "category":         "meeting",
  "reminder_minutes": 15
}
```

#### ショートカットで適用

1. **「URLの内容を取得」**
   - URL: `https://your-server/templates/1/apply`
   - メソッド: `POST`
   - JSON ボディ:
     ```json
     { "dates": ["2026-04-07","2026-04-14","2026-04-21"] }
     ```
2. **「辞書の値を取得」** → キー `created` で登録件数を確認

---

### 3. リマインダー通知（ポーリング方式）

ショートカットを「オートメーション → 時刻」で毎時実行：

1. **「URLの内容を取得」** → `GET https://your-server/reminders/pending`
2. **「辞書の値を取得」** → `count`
3. **「もし〜なら」** → count > 0 のとき:
   - **「辞書の値を取得」** → `summary`
   - **「通知を表示」** → summary を表示
   - **「URLの内容を取得」** → `POST /reminders/<event_id>/ack`（配信済みマーク）

---

### 4. 位置情報トリガー（会社到着で自動記録）

#### ルールを事前に登録

```
POST /location/rules
{
  "name":      "会社に到着",
  "lat":       35.6895,
  "lng":       139.6917,
  "radius_m":  300,
  "trigger":   "arrive",
  "action": {
    "title":    "出社記録",
    "start":    "09:00",
    "end":      "09:15",
    "category": "work"
  }
}
```

#### ショートカットで「オートメーション → 到着時」に実行

1. **「現在地を取得」**
2. **「URLの内容を取得」**
   - URL: `https://your-server/location/trigger`
   - メソッド: `POST`
   - JSON ボディ:
     ```json
     {
       "lat":     "[緯度]",
       "lng":     "[経度]",
       "trigger": "arrive"
     }
     ```
3. **「辞書の値を取得」** → `message` で結果を確認

---

### 5. Slack から予定を登録する（Slash Command）

Slack App の Slash Command Request URL に設定：
```
POST https://your-server/webhook/slack
```

Slackで使用：
```
/event 定例ミーティング 2026-04-07 10:00 11:00
```

---

### 6. Zapier / IFTTT から自動登録する

汎用 Webhook エンドポイントに POST：
```
POST https://your-server/webhook/generic
{
  "title":    "Zapier 連携イベント",
  "date":     "2026-04-07",
  "start":    "14:00",
  "end":      "15:00",
  "source":   "zapier"
}
```
