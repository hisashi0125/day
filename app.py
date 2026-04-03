"""
カレンダー一括設定 API サーバー
iPhone ショートカットアプリから呼び出して、カレンダーイベントを一括登録・管理する。

追加機能:
  - 位置情報トリガー  : 特定の場所に到着/出発したらイベントを自動登録
  - リマインダー通知  : イベント前に通知キューを積む（ショートカットでポーリング）
  - 定型文テンプレート: よく使う予定設定を保存して再利用
  - Webhook受信      : Slack等の外部サービスからイベントを受け取って自動登録
"""

from flask import Flask, request, jsonify
from datetime import datetime, date, timedelta
import os

app = Flask(__name__)

# -----------------------------------------------------------------------
# インメモリストレージ（本番では DB に置き換える）
# -----------------------------------------------------------------------
events: list[dict] = []
templates: list[dict] = []        # 定型文テンプレート
reminders: list[dict] = []        # 通知キュー
location_rules: list[dict] = []   # 位置情報トリガールール


# -----------------------------------------------------------------------
# ユーティリティ
# -----------------------------------------------------------------------

def parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def event_to_dict(ev: dict) -> dict:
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


def next_event_id() -> int:
    return max((e["id"] for e in events), default=0) + 1


def next_template_id() -> int:
    return max((t["id"] for t in templates), default=0) + 1


def next_rule_id() -> int:
    return max((r["id"] for r in location_rules), default=0) + 1


def _merge_params() -> dict:
    """JSON / フォーム / クエリパラメータを統合して返す。"""
    if request.is_json:
        return request.get_json(force=True) or {}
    if request.form:
        return request.form.to_dict()
    return request.args.to_dict()


def _register_event(ev_date: date, title: str, start: str, end: str, **kwargs) -> dict:
    """イベントを登録してリマインダーも積む。"""
    ev = {
        "id":       next_event_id(),
        "date":     ev_date,
        "title":    title,
        "start":    start,
        "end":      end,
        "category": kwargs.get("category", ""),
        "color":    kwargs.get("color", "#1a73e8"),
        "note":     kwargs.get("note", ""),
        "repeat":   kwargs.get("repeat", "none"),
    }
    events.append(ev)

    # リマインダーを自動生成（minutes_before が指定されていれば）
    minutes_before = kwargs.get("reminder_minutes")
    if minutes_before is not None:
        try:
            dt = datetime.combine(ev_date, datetime.strptime(start, "%H:%M").time())
            remind_at = dt - timedelta(minutes=int(minutes_before))
            reminders.append({
                "event_id":  ev["id"],
                "title":     title,
                "remind_at": remind_at.isoformat(),
                "delivered": False,
            })
        except ValueError:
            pass

    return ev


# -----------------------------------------------------------------------
# 既存エンドポイント
# -----------------------------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    return jsonify({
        "service": "カレンダー一括設定 API",
        "version": "2.0.0",
        "endpoints": {
            "events": [
                "GET    /events",
                "GET    /events/today",
                "POST   /events/bulk",
                "POST   /events/from-shortcut",
                "GET    /events/<id>",
                "DELETE /events/<id>",
            ],
            "templates": [
                "GET    /templates",
                "POST   /templates",
                "POST   /templates/<id>/apply",
                "DELETE /templates/<id>",
            ],
            "reminders": [
                "GET    /reminders/pending   — 未配信の通知を取得（ショートカットでポーリング）",
                "POST   /reminders/<id>/ack  — 配信済みにマーク",
            ],
            "location": [
                "POST   /location/trigger    — 位置情報を受け取りルールを評価",
                "GET    /location/rules",
                "POST   /location/rules",
                "DELETE /location/rules/<id>",
            ],
            "webhook": [
                "POST   /webhook/slack       — Slack からの通知を受け取りイベント登録",
                "POST   /webhook/generic     — 汎用 Webhook 受信",
            ],
        },
    })


@app.route("/events", methods=["GET"])
def list_events():
    from_date = request.args.get("from")
    to_date   = request.args.get("to")
    category  = request.args.get("category")

    result = list(events)
    if from_date:
        result = [e for e in result if e["date"] >= parse_date(from_date)]
    if to_date:
        result = [e for e in result if e["date"] <= parse_date(to_date)]
    if category:
        result = [e for e in result if e.get("category") == category]

    result.sort(key=lambda e: (e["date"], e["start"]))
    return jsonify({"count": len(result), "events": [event_to_dict(e) for e in result]})


@app.route("/events/today", methods=["GET"])
def today_events():
    today = date.today()
    result = sorted([e for e in events if e["date"] == today], key=lambda e: e["start"])
    return jsonify({
        "date":    str(today),
        "count":   len(result),
        "events":  [event_to_dict(e) for e in result],
        "summary": "、".join(e["title"] for e in result) if result else "今日の予定はありません",
    })


@app.route("/events/bulk", methods=["POST"])
def bulk_create():
    data = request.get_json(force=True)
    if not data:
        return jsonify({"error": "JSON ボディが必要です"}), 400

    dates_raw = data.get("dates", [])
    title = data.get("title", "").strip()
    start = data.get("start", "")
    end   = data.get("end", "")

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
        ev = _register_event(
            ev_date, title, start, end,
            category=data.get("category", ""),
            color=data.get("color", "#1a73e8"),
            note=data.get("note", ""),
            repeat=data.get("repeat", "none"),
            reminder_minutes=data.get("reminder_minutes"),
        )
        created.append(event_to_dict(ev))

    return jsonify({"created": len(created), "events": created}), 201


@app.route("/events/from-shortcut", methods=["POST"])
def from_shortcut():
    params = _merge_params()

    date_str = params.get("date", str(date.today()))
    try:
        ev_date = parse_date(date_str)
    except ValueError:
        return jsonify({"error": f"日付フォーマットが不正: {date_str}"}), 400

    start = params.get("start", "09:00")
    end   = params.get("end",   "10:00")
    if start >= end:
        end = f"{int(start.split(':')[0]) + 1:02d}:{start.split(':')[1]}"

    ev = _register_event(
        ev_date,
        params.get("title", "ショートカット予定"),
        start, end,
        category=params.get("category", ""),
        color=params.get("color", "#1a73e8"),
        note=params.get("note", ""),
        reminder_minutes=params.get("reminder_minutes"),
    )
    return jsonify({
        "status":  "登録しました",
        "event":   event_to_dict(ev),
        "message": f"「{ev['title']}」を {date_str} {start}〜{end} に登録しました。",
    }), 201


@app.route("/events/<int:event_id>", methods=["GET"])
def get_event(event_id: int):
    ev = next((e for e in events if e["id"] == event_id), None)
    if ev is None:
        return jsonify({"error": "イベントが見つかりません"}), 404
    return jsonify(event_to_dict(ev))


@app.route("/events/<int:event_id>", methods=["DELETE"])
def delete_event(event_id: int):
    idx = next((i for i, e in enumerate(events) if e["id"] == event_id), None)
    if idx is None:
        return jsonify({"error": "イベントが見つかりません"}), 404
    removed = events.pop(idx)
    # 紐づくリマインダーも削除
    reminders[:] = [r for r in reminders if r["event_id"] != event_id]
    return jsonify({"deleted": event_to_dict(removed)})


# -----------------------------------------------------------------------
# 定型文テンプレート
# -----------------------------------------------------------------------

@app.route("/templates", methods=["GET"])
def list_templates():
    """保存済みテンプレート一覧を返す。"""
    return jsonify({"count": len(templates), "templates": templates})


@app.route("/templates", methods=["POST"])
def create_template():
    """
    テンプレートを保存する。

    {
      "name":             "週次定例",      // 必須・表示名
      "title":            "週次定例ミーティング",
      "start":            "10:00",
      "end":              "11:00",
      "category":         "meeting",
      "color":            "#1a73e8",
      "note":             "アジェンダ: ...",
      "reminder_minutes": 15             // 開始何分前に通知するか
    }
    """
    data = request.get_json(force=True) or {}
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"error": "name は必須です"}), 400

    tmpl = {
        "id":               next_template_id(),
        "name":             name,
        "title":            data.get("title", name),
        "start":            data.get("start", "09:00"),
        "end":              data.get("end",   "10:00"),
        "category":         data.get("category", ""),
        "color":            data.get("color", "#1a73e8"),
        "note":             data.get("note", ""),
        "reminder_minutes": data.get("reminder_minutes"),
    }
    templates.append(tmpl)
    return jsonify({"created": tmpl}), 201


@app.route("/templates/<int:tmpl_id>/apply", methods=["POST"])
def apply_template(tmpl_id: int):
    """
    テンプレートを指定した日付群に適用してイベントを一括登録する。

    {
      "dates": ["2026-04-07", "2026-04-14", "2026-04-21"],
      "title": "上書きタイトル（省略可）"
    }
    """
    tmpl = next((t for t in templates if t["id"] == tmpl_id), None)
    if tmpl is None:
        return jsonify({"error": "テンプレートが見つかりません"}), 404

    data = request.get_json(force=True) or {}
    dates_raw = data.get("dates", [])
    if not dates_raw:
        return jsonify({"error": "dates は必須です"}), 400

    title = data.get("title", tmpl["title"])
    created = []
    for date_str in dates_raw:
        try:
            ev_date = parse_date(date_str)
        except ValueError:
            return jsonify({"error": f"日付フォーマットが不正: {date_str}"}), 400
        ev = _register_event(
            ev_date, title, tmpl["start"], tmpl["end"],
            category=tmpl["category"],
            color=tmpl["color"],
            note=tmpl["note"],
            reminder_minutes=tmpl.get("reminder_minutes"),
        )
        created.append(event_to_dict(ev))

    return jsonify({
        "template": tmpl["name"],
        "created":  len(created),
        "events":   created,
    }), 201


@app.route("/templates/<int:tmpl_id>", methods=["DELETE"])
def delete_template(tmpl_id: int):
    idx = next((i for i, t in enumerate(templates) if t["id"] == tmpl_id), None)
    if idx is None:
        return jsonify({"error": "テンプレートが見つかりません"}), 404
    removed = templates.pop(idx)
    return jsonify({"deleted": removed})


# -----------------------------------------------------------------------
# リマインダー通知
# -----------------------------------------------------------------------

@app.route("/reminders/pending", methods=["GET"])
def pending_reminders():
    """
    現在時刻を過ぎた未配信リマインダーを返す。
    iPhone ショートカットで定期的にポーリングして通知を出す用途。

    クエリパラメータ:
      now: ISO8601 形式の現在時刻（省略時はサーバー時刻）
    """
    now_str = request.args.get("now")
    now = datetime.fromisoformat(now_str) if now_str else datetime.now()

    due = [
        r for r in reminders
        if not r["delivered"] and datetime.fromisoformat(r["remind_at"]) <= now
    ]
    return jsonify({
        "count":     len(due),
        "reminders": due,
        # ショートカットの「辞書の値を取得」で summary を使うと便利
        "summary":   "、".join(r["title"] for r in due) if due else "",
    })


@app.route("/reminders/<int:event_id>/ack", methods=["POST"])
def ack_reminder(event_id: int):
    """通知済みにマークする。ショートカットで通知後に呼ぶ。"""
    updated = 0
    for r in reminders:
        if r["event_id"] == event_id and not r["delivered"]:
            r["delivered"] = True
            updated += 1
    if updated == 0:
        return jsonify({"error": "対象リマインダーが見つかりません"}), 404
    return jsonify({"acked": updated})


# -----------------------------------------------------------------------
# 位置情報トリガー
# -----------------------------------------------------------------------

@app.route("/location/rules", methods=["GET"])
def list_location_rules():
    """登録済みの位置情報トリガールール一覧。"""
    return jsonify({"count": len(location_rules), "rules": location_rules})


@app.route("/location/rules", methods=["POST"])
def create_location_rule():
    """
    位置情報トリガールールを登録する。

    {
      "name":      "会社に到着",           // ルール名
      "lat":       35.6895,               // 緯度
      "lng":       139.6917,              // 経度
      "radius_m":  200,                   // 半径（メートル）
      "trigger":   "arrive",              // arrive / leave
      "action": {
        "title":    "出社記録",
        "start":    "09:00",
        "end":      "09:15",
        "category": "work"
      }
    }
    """
    data = request.get_json(force=True) or {}
    for field in ("name", "lat", "lng", "action"):
        if field not in data:
            return jsonify({"error": f"{field} は必須です"}), 400

    rule = {
        "id":       next_rule_id(),
        "name":     data["name"],
        "lat":      float(data["lat"]),
        "lng":      float(data["lng"]),
        "radius_m": float(data.get("radius_m", 200)),
        "trigger":  data.get("trigger", "arrive"),
        "action":   data["action"],
        "enabled":  True,
    }
    location_rules.append(rule)
    return jsonify({"created": rule}), 201


@app.route("/location/rules/<int:rule_id>", methods=["DELETE"])
def delete_location_rule(rule_id: int):
    idx = next((i for i, r in enumerate(location_rules) if r["id"] == rule_id), None)
    if idx is None:
        return jsonify({"error": "ルールが見つかりません"}), 404
    removed = location_rules.pop(idx)
    return jsonify({"deleted": removed})


@app.route("/location/trigger", methods=["POST"])
def location_trigger():
    """
    iPhone ショートカットの「現在地を取得」アクション後にこのエンドポイントを呼ぶ。
    登録済みルールと照合し、条件が一致したイベントを自動登録する。

    {
      "lat":     35.6895,
      "lng":     139.6917,
      "trigger": "arrive"    // arrive / leave
    }
    """
    data = request.get_json(force=True) or {}
    try:
        user_lat  = float(data["lat"])
        user_lng  = float(data["lng"])
    except (KeyError, ValueError):
        return jsonify({"error": "lat と lng は必須です（数値）"}), 400

    trigger_type = data.get("trigger", "arrive")

    import math
    def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        """ハーバーサイン公式で2点間の距離（メートル）を返す。"""
        R = 6_371_000
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlng = math.radians(lng2 - lng1)
        a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlng/2)**2
        return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    triggered_events = []
    for rule in location_rules:
        if not rule["enabled"]:
            continue
        if rule["trigger"] != trigger_type:
            continue
        dist = distance_m(user_lat, user_lng, rule["lat"], rule["lng"])
        if dist > rule["radius_m"]:
            continue

        action = rule["action"]
        today = date.today()
        start = action.get("start", "09:00")
        end   = action.get("end",   "10:00")
        ev = _register_event(
            today,
            action.get("title", rule["name"]),
            start, end,
            category=action.get("category", ""),
            color=action.get("color", "#1a73e8"),
            note=f"位置情報トリガー: {rule['name']} (距離 {dist:.0f}m)",
            reminder_minutes=action.get("reminder_minutes"),
        )
        triggered_events.append({
            "rule":  rule["name"],
            "event": event_to_dict(ev),
        })

    return jsonify({
        "evaluated": len(location_rules),
        "triggered": len(triggered_events),
        "results":   triggered_events,
        "message":   f"{len(triggered_events)}件のルールが発動しました。" if triggered_events else "発動したルールはありません。",
    })


# -----------------------------------------------------------------------
# Webhook 受信
# -----------------------------------------------------------------------

@app.route("/webhook/slack", methods=["POST"])
def webhook_slack():
    """
    Slack の Outgoing Webhook / Slash Command からイベントを登録する。

    Slash Command 例: /event 定例ミーティング 2026-04-07 10:00 11:00
    本文フォーマット: text=定例ミーティング 2026-04-07 10:00 11:00
    """
    # Slack は application/x-www-form-urlencoded で送信する
    text = (request.form.get("text") or request.args.get("text") or "").strip()
    if not text:
        return jsonify({"response_type": "ephemeral", "text": "使い方: /event <タイトル> <日付> <開始> <終了>"}), 200

    parts = text.split(None, 3)
    if len(parts) < 4:
        return jsonify({
            "response_type": "ephemeral",
            "text": "パラメータ不足。例: /event 定例 2026-04-07 10:00 11:00",
        }), 200

    title, date_str, start, end = parts[0], parts[1], parts[2], parts[3]
    try:
        ev_date = parse_date(date_str)
    except ValueError:
        return jsonify({"response_type": "ephemeral", "text": f"日付フォーマット不正: {date_str}"}), 200

    ev = _register_event(ev_date, title, start, end, category="meeting", color="#4a90d9")
    return jsonify({
        "response_type": "in_channel",
        "text": f"予定を登録しました :calendar:\n*{title}* — {date_str} {start}〜{end}",
    })


@app.route("/webhook/generic", methods=["POST"])
def webhook_generic():
    """
    汎用 Webhook エンドポイント。
    任意のサービス（Zapier, IFTTT, Make 等）から JSON で呼び出す。

    {
      "title":    "予定タイトル",   // 必須
      "date":     "2026-04-07",    // 省略時 今日
      "start":    "09:00",
      "end":      "10:00",
      "category": "work",
      "note":     "メモ",
      "source":   "zapier"         // 呼び出し元（記録用）
    }
    """
    data = _merge_params()
    title = data.get("title", "").strip()
    if not title:
        return jsonify({"error": "title は必須です"}), 400

    date_str = data.get("date", str(date.today()))
    try:
        ev_date = parse_date(date_str)
    except ValueError:
        return jsonify({"error": f"日付フォーマットが不正: {date_str}"}), 400

    start = data.get("start", "09:00")
    end   = data.get("end",   "10:00")
    source = data.get("source", "webhook")

    ev = _register_event(
        ev_date, title, start, end,
        category=data.get("category", ""),
        color=data.get("color", "#1a73e8"),
        note=f"[{source}] {data.get('note', '')}".strip(" []"),
        reminder_minutes=data.get("reminder_minutes"),
    )
    return jsonify({
        "status":  "ok",
        "source":  source,
        "event":   event_to_dict(ev),
        "message": f"「{title}」を {date_str} {start}〜{end} に登録しました。",
    }), 201


# -----------------------------------------------------------------------
# 起動
# -----------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
