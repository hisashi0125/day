#!/usr/bin/env python3
"""X (Twitter) ツイート自動化ボット"""

import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import schedule
import tweepy
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("tweet_bot.log"),
    ],
)
logger = logging.getLogger(__name__)


def get_client() -> tweepy.Client:
    required = [
        "X_API_KEY",
        "X_API_SECRET",
        "X_ACCESS_TOKEN",
        "X_ACCESS_TOKEN_SECRET",
        "X_BEARER_TOKEN",
    ]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        logger.error("環境変数が未設定です: %s", ", ".join(missing))
        sys.exit(1)

    return tweepy.Client(
        bearer_token=os.getenv("X_BEARER_TOKEN"),
        consumer_key=os.getenv("X_API_KEY"),
        consumer_secret=os.getenv("X_API_SECRET"),
        access_token=os.getenv("X_ACCESS_TOKEN"),
        access_token_secret=os.getenv("X_ACCESS_TOKEN_SECRET"),
    )


def post_tweet(client: tweepy.Client, text: str) -> bool:
    try:
        response = client.create_tweet(text=text)
        tweet_id = response.data["id"]
        logger.info("ツイート投稿成功 (ID: %s): %s", tweet_id, text[:50])
        return True
    except tweepy.errors.TweepyException as e:
        logger.error("ツイート投稿失敗: %s", e)
        return False


def load_tweets(tweets_file: str = "tweets.json") -> list[dict]:
    path = Path(tweets_file)
    if not path.exists():
        logger.error("ツイートファイルが見つかりません: %s", tweets_file)
        return []
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def schedule_tweets(client: tweepy.Client, tweets: list[dict]) -> None:
    for tweet in tweets:
        text = tweet.get("text", "")
        scheduled_time = tweet.get("schedule")
        if not text or not scheduled_time:
            continue

        schedule.every().day.at(scheduled_time).do(post_tweet, client=client, text=text)
        logger.info("スケジュール登録: %s → '%s...'", scheduled_time, text[:30])


def run_scheduler() -> None:
    client = get_client()
    tweets = load_tweets()
    if not tweets:
        logger.warning("ツイートデータが空です。tweets.json を確認してください。")
        return

    schedule_tweets(client, tweets)
    logger.info("スケジューラー起動。Ctrl+C で停止。")

    try:
        while True:
            schedule.run_pending()
            time.sleep(30)
    except KeyboardInterrupt:
        logger.info("スケジューラーを停止しました。")


def post_now(text: str) -> None:
    client = get_client()
    success = post_tweet(client, text)
    sys.exit(0 if success else 1)


def post_all_now() -> None:
    client = get_client()
    tweets = load_tweets()
    if not tweets:
        return
    for tweet in tweets:
        text = tweet.get("text", "")
        if text:
            post_tweet(client, text)
            time.sleep(2)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="X (Twitter) ツイート自動化ボット")
    subparsers = parser.add_subparsers(dest="command")

    # schedule: tweets.json のスケジュールに従って自動投稿
    subparsers.add_parser("schedule", help="スケジュールに従って自動投稿")

    # post: 今すぐ1件投稿
    post_parser = subparsers.add_parser("post", help="今すぐツイートを投稿")
    post_parser.add_argument("text", help="投稿するテキスト")

    # post-all: tweets.json の全ツイートを今すぐ投稿
    subparsers.add_parser("post-all", help="tweets.json の全ツイートを今すぐ投稿")

    args = parser.parse_args()

    if args.command == "schedule":
        run_scheduler()
    elif args.command == "post":
        post_now(args.text)
    elif args.command == "post-all":
        post_all_now()
    else:
        parser.print_help()
