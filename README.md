# day — X ツイート自動化ボット

X (Twitter) API v2 を使ったツイート自動投稿ツールです。

## セットアップ

```bash
pip install -r requirements.txt
cp .env.example .env
# .env を編集して API キーを設定
```

### API キーの取得

1. [Twitter Developer Portal](https://developer.twitter.com/en/portal/dashboard) でアプリを作成
2. **Free** プランでも v2 の書き込みが可能（月1500件まで）
3. 以下のキーを `.env` に設定：
   - `X_API_KEY` / `X_API_SECRET` — Consumer Keys
   - `X_ACCESS_TOKEN` / `X_ACCESS_TOKEN_SECRET` — Access Token & Secret
   - `X_BEARER_TOKEN` — Bearer Token

## 使い方

### 今すぐ1件ツイート

```bash
python tweet_bot.py post "テスト投稿です！"
```

### tweets.json のスケジュールで自動投稿

```bash
python tweet_bot.py schedule
```

### tweets.json の全件を今すぐ投稿（テスト用）

```bash
python tweet_bot.py post-all
```

## tweets.json の書き方

```json
[
  {
    "text": "投稿内容（280文字以内）",
    "schedule": "09:00"
  }
]
```

`schedule` は `HH:MM` 形式（毎日その時刻に投稿）。

## ログ

`tweet_bot.log` に投稿履歴が記録されます。
