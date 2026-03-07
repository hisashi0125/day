"""
カレンダー一括設定 API サーバー
iPhone ショートカットアプリから呼び出して、カレンダーイベントを一括登録・管理する。
"""

from flask import Flask, request, jsonify
from datetime import datetime, date, timedelta
import json
import os

app = Flask(__name__)

# シンプルなインメモリストレージ（本番では DB に置き換える）
events: list[dict] = []


# -----------------------------------------------------------------------
# ユーティリティ
# -----------------------------------------------------------------------

def parse_date(s: str) -> date:
    """YYYY-MM-DD を date に変換。"""
    return datetime.strptime(s, "%Y-%m-%d").date()


def event_to_dict(ev: dict) -> dict:
    """レスポンス用に整形。"""
    return {
        "id":       ev["id"],
        "date":     str(ev["date"]),
        "title":    ev["title"],
        "start":    ev["start"],
        "end":      ev["end"],
        "category": ev.get("category", ""),
        "color":    ev.get("color", "#1a73e8"),
        "note":     ev.get("note", ""),
        "repeat":   ev.get("repeat", "none"),
    }


def next_id() -> int:
    return max((e["id"] for e in events), default=0) + 1


def expand_repeat(base: dict, until: date) -> list[dict]:
    """repeat フィールドに応じて繰り返しイベントを展開する。"""
    rule = base.get("repeat", "none")
    if rule == "none":
        return [base]

    result = []
    current = base["date"]
    idx = 0
    while current <= until:
        ev = {**base, "date": current, "id": base["id"] + idx * 10000}
        result.append(ev)
        if rule == "daily":
            current += timedelta(days=1)
        elif rule == "weekly":
            current += timedelta(weeks=1)
        elif rule == "monthly":
            m = current.month + 1
            y = current.year + (m - 1) // 12
            m = (m - 1) % 12 + 1
            try:
                current = current.replace(year=y, month=m)
            except ValueError:
                break
        else:
            break
        idx += 1
    return result


# -----------------------------------------------------------------------
# エンドポイント
# -----------------------------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    return jsonify({
        "service": "カレンダー一括設定 API",
        "version": "1.0.0",
        "endpoints": [
            "GET  /events            — イベント一覧を取得",
            "POST /events/bulk       — 複数日にイベントを一括登録",
            "DELETE /events/<id>     — イベントを削除",
            "GET  /events/today      — 今日のイベントを取得（ショートカット向け）",
            "POST /events/from-shortcut — ショートカットから簡易登録",
        ],
    })


@app.route("/events", methods=["GET"])
def list_events():
    """
    クエリパラメータ:
      from  : YYYY-MM-DD（開始日、省略可）
      to    : YYYY-MM-DD（終了日、省略可）
      category: カテゴリでフィルタ
    """
    from_date = request.args.get("from")
    to_date   = request.args.get("to")
    category  = request.args.get("category")

    result = list(events)

    if from_date:
        fd = parse_date(from_date)
        result = [e for e in result if e["date"] >= fd]
    if to_date:
        td = parse_date(to_date)
        result = [e for e in result if e["date"] <= td]
    if category:
        result = [e for e in result if e.get("category") == category]

    result.sort(key=lambda e: (e["date"], e["start"]))
    return jsonify({"count": len(result), "events": [event_to_dict(e) for e in result]})


@app.route("/events/today", methods=["GET"])
def today_events():
    """今日のイベントを返す（iPhone ショートカットから朝に呼ぶ用途など）。"""
    today = date.today()
    result = [e for e in events if e["date"] == today]
    result.sort(key=lambda e: e["start"])
    return jsonify({
        "date":   str(today),
        "count":  len(result),
        "events": [event_to_dict(e) for e in result],
        "summary": "、".join(e["title"] for e in result) if result else "今日の予定はありません",
    })


@app.route("/events/bulk", methods=["POST"])
def bulk_create():
    """
    複数の日付に対して同じ設定のイベントを一括登録する。

    リクエスト JSON:
    {
      "dates":    ["2026-03-10", "2026-03-11", ...],  // 必須
      "title":    "定例ミーティング",                   // 必須
      "start":    "09:00",                             // 必須
      "end":      "10:00",                             // 必須
      "category": "meeting",                           // 省略可
      "color":    "#1a73e8",                           // 省略可
      "note":     "メモ",                              // 省略可
      "repeat":   "none"                               // none/daily/weekly/monthly
    }
    """
    data = request.get_json(force=True)

    if not data:
        return jsonify({"error": "JSON ボディが必要です"}), 400

    dates_raw = data.get("dates", [])
    title     = data.get("title", "").strip()
    start     = data.get("start", "")
    end       = data.get("end", "")

    if not dates_raw:
        return jsonify({"error": "dates は必須です"}), 400
    if not title:
        return jsonify({"error": "title は必須です"}), 400
    if not start or not end:
        return jsonify({"error": "start と end は必須です"}), 400
    if start >= end:
        return jsonify({"error": "end は start より後にしてください"}), 400

    created = []
    for date_str in dates_raw:
        try:
            ev_date = parse_date(date_str)
        except ValueError:
            return jsonify({"error": f"日付フォーマットが不正です: {date_str}"}), 400

        ev = {
            "id":       next_id(),
            "date":     ev_date,
            "title":    title,
            "start":    start,
            "end":      end,
            "category": data.get("category", ""),
            "color":    data.get("color", "#1a73e8"),
            "note":     data.get("note", ""),
            "repeat":   data.get("repeat", "none"),
        }
        events.append(ev)
        created.append(event_to_dict(ev))

    return jsonify({"created": len(created), "events": created}), 201


@app.route("/events/from-shortcut", methods=["POST"])
def from_shortcut():
    """
    iPhone ショートカットから簡単に呼べる簡易エンドポイント。
    フォームデータ・JSON・クエリパラメータのいずれでも受け付ける。

    パラメータ:
      title    : 予定タイトル（省略時 "ショートカット予定"）
      date     : YYYY-MM-DD（省略時 今日）
      start    : HH:MM（省略時 09:00）
      end      : HH:MM（省略時 10:00）
      category : カテゴリ（省略可）
      note     : メモ（省略可）
    """
    # JSON / フォーム / クエリパラメータ を統合して取得
    if request.is_json:
        params = request.get_json(force=True) or {}
    elif request.form:
        params = request.form.to_dict()
    else:
        params = request.args.to_dict()

    date_str = params.get("date", str(date.today()))
    try:
        ev_date = parse_date(date_str)
    except ValueError:
        return jsonify({"error": f"日付フォーマットが不正: {date_str}"}), 400

    start = params.get("start", "09:00")
    end   = params.get("end",   "10:00")
    if start >= end:
        end_h = int(start.split(":")[0]) + 1
        end   = f"{end_h:02d}:{start.split(':')[1]}"

    ev = {
        "id":       next_id(),
        "date":     ev_date,
        "title":    params.get("title", "ショートカット予定"),
        "start":    start,
        "end":      end,
        "category": params.get("category", ""),
        "color":    params.get("color", "#1a73e8"),
        "note":     params.get("note", ""),
        "repeat":   "none",
    }
    events.append(ev)

    return jsonify({
        "status":  "登録しました",
        "event":   event_to_dict(ev),
        "message": f"「{ev['title']}」を {date_str} {start}〜{end} に登録しました。",
    }), 201


@app.route("/events/<int:event_id>", methods=["DELETE"])
def delete_event(event_id: int):
    """指定 ID のイベントを削除する。"""
    idx = next((i for i, e in enumerate(events) if e["id"] == event_id), None)
    if idx is None:
        return jsonify({"error": "イベントが見つかりません"}), 404

    removed = events.pop(idx)
    return jsonify({"deleted": event_to_dict(removed)})


@app.route("/events/<int:event_id>", methods=["GET"])
def get_event(event_id: int):
    ev = next((e for e in events if e["id"] == event_id), None)
    if ev is None:
        return jsonify({"error": "イベントが見つかりません"}), 404
    return jsonify(event_to_dict(ev))


# -----------------------------------------------------------------------
# 起動
# -----------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
