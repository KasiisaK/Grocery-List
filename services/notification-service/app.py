"""notification-service: reacts to events, nothing waits for it.
Consumes: member.added  (tells the invited person)
          user.deleted  (deletes that user's notifications)"""
import os

from flask import jsonify

from common.auth import current_user_id, require_auth
from common.db import get_conn, init_db
from common.events import start_consumer
from common.web import create_app

app = create_app(__name__, "/api/v2/notifications")


@app.get("/api/v2/notifications")
@require_auth
def get_notifications():
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT id, message, is_read, created_at FROM notifications
               WHERE user_id = %s ORDER BY created_at DESC LIMIT 50""",
            (current_user_id(),),
        ).fetchall()
    return jsonify(rows)


@app.post("/api/v2/notifications/read")
@require_auth
def mark_all_read():
    with get_conn() as conn:
        conn.execute("UPDATE notifications SET is_read = true WHERE user_id = %s AND NOT is_read",
                     (current_user_id(),))
    return "", 204


def on_event(conn, event):
    if event["routing_key"] == "user.deleted":
        conn.execute("DELETE FROM notifications WHERE user_id = %s::uuid",
                     (event["payload"]["user_id"],))
        return
    if event["routing_key"] != "member.added":
        return
    # Idempotency: handle each event id only once, even if RabbitMQ delivers it twice
    if event["event_id"]:
        first_time = conn.execute(
            "INSERT INTO processed_events (event_id) VALUES (%s::uuid) "
            "ON CONFLICT DO NOTHING RETURNING event_id",
            (event["event_id"],),
        ).fetchone()
        if first_time is None:
            return
    p = event["payload"]
    conn.execute(
        "INSERT INTO notifications (user_id, message) VALUES (%s::uuid, %s)",
        (p["user_id"], f"{p['invited_by']} added you to \"{p['list_title']}\" as {p['role']}"),
    )


init_db(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"))
start_consumer("notification-service.q", on_event)
