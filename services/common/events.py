"""Publishing and consuming events (RabbitMQ), with the patterns from Tutorial 14.

PUBLISHING uses the transactional OUTBOX pattern:
  1. A request handler writes its change AND an event row in the SAME database
     transaction:  emit(conn, "list.deleted", {...})
  2. A background thread reads unpublished rows and publishes them with publisher
     confirms, then marks them published.
  So an event is never lost between "committed" and "sent". If the broker is down the
  rows simply wait. Delivery is at-least-once, so consumers must be idempotent.

CONSUMING: manual acks, prefetch, a few retries, then the dead-letter queue.
pika connections are not thread-safe, so every thread opens its own."""
import json
import os
import threading
import time

import pika

from .db import get_conn
from .topology import EXCHANGE, declare_topology

MAX_RETRIES = 3  # retries after the first failed attempt


def log(message):
    print(f"[events] {message}", flush=True)


def _connection_params():
    return pika.ConnectionParameters(
        host=os.environ.get("RABBITMQ_HOST", "localhost"),
        port=int(os.environ.get("RABBITMQ_PORT", "5672")),
        credentials=pika.PlainCredentials(
            os.environ.get("RABBITMQ_USER", "guest"),
            os.environ.get("RABBITMQ_PASSWORD", "guest"),
        ),
        heartbeat=60,
        blocked_connection_timeout=30,
    )


# ---------------------------------------------------------------------------
# Publishing (outbox)
# ---------------------------------------------------------------------------
def emit(conn, routing_key, payload):
    """Record an event in the outbox, using the caller's database transaction."""
    conn.execute(
        "INSERT INTO outbox (routing_key, payload) VALUES (%s, %s::jsonb)",
        (routing_key, json.dumps(payload)),
    )


def _publish_pending(channel, batch=50):
    """Publish unpublished outbox rows. Returns how many were sent."""
    sent = 0
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, event_id, routing_key, payload
            FROM outbox
            WHERE published_at IS NULL
            ORDER BY id
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            (batch,),
        ).fetchall()
        for row in rows:
            # mandatory=True + confirms: raises if the broker could not route or accept it
            channel.basic_publish(
                exchange=EXCHANGE,
                routing_key=row["routing_key"],
                body=json.dumps(row["payload"]),
                properties=pika.BasicProperties(
                    delivery_mode=2,                  # persistent message
                    content_type="application/json",
                    message_id=str(row["event_id"]),  # lets consumers detect duplicates
                ),
                mandatory=True,
            )
            conn.execute("UPDATE outbox SET published_at = now() WHERE id = %s", (row["id"],))
            sent += 1
    return sent


def _outbox_loop(poll_seconds):
    while True:
        connection = None
        try:
            connection = pika.BlockingConnection(_connection_params())
            channel = connection.channel()
            declare_topology(channel)
            channel.confirm_delivery()
            log("outbox publisher connected")
            while True:
                if _publish_pending(channel) == 0:
                    connection.sleep(poll_seconds)  # also keeps the heartbeat alive
        except Exception as error:
            log(f"outbox publisher problem: {error!r}; retrying in 5 s")
            time.sleep(5)
        finally:
            if connection is not None and connection.is_open:
                try:
                    connection.close()
                except Exception:
                    pass


def start_outbox_publisher(poll_seconds=0.5):
    threading.Thread(target=_outbox_loop, args=(poll_seconds,), daemon=True, name="outbox").start()


# ---------------------------------------------------------------------------
# Consuming
# ---------------------------------------------------------------------------
def handle_delivery(channel, method, properties, body, queue, handler):
    """Process one delivery: ack on success, retry a few times, then dead-letter it."""
    headers = properties.headers or {}
    retries = int(headers.get("x-retry-count", 0))
    # After a retry the message comes back through the default exchange,
    # so the ORIGINAL routing key is kept in a header.
    routing_key = headers.get("x-original-routing-key", method.routing_key)
    try:
        event = {
            "event_id": properties.message_id,
            "routing_key": routing_key,
            "payload": json.loads(body),
        }
    except ValueError:
        log(f"{queue}: unreadable message, dead-lettering it")
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        return

    try:
        with get_conn() as conn:
            handler(conn, event)  # one database transaction per event
        channel.basic_ack(delivery_tag=method.delivery_tag)
    except Exception as error:
        log(f"{queue}: failed on {routing_key} (attempt {retries + 1}): {error!r}")
        if retries >= MAX_RETRIES:
            log(f"{queue}: giving up, message goes to the dead-letter queue")
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
            return
        time.sleep(min(2 ** retries, 8))  # simple backoff
        channel.basic_publish(
            exchange="",
            routing_key=queue,
            body=body,
            properties=pika.BasicProperties(
                delivery_mode=2,
                content_type="application/json",
                message_id=properties.message_id,
                headers={**headers, "x-retry-count": retries + 1,
                         "x-original-routing-key": routing_key},
            ),
            mandatory=True,
        )
        channel.basic_ack(delivery_tag=method.delivery_tag)  # the retry copy is queued


def _consume_loop(queue, handler):
    while True:
        connection = None
        try:
            connection = pika.BlockingConnection(_connection_params())
            channel = connection.channel()
            declare_topology(channel)
            channel.confirm_delivery()      # for the retry republish above
            channel.basic_qos(prefetch_count=10)
            channel.basic_consume(
                queue=queue,
                on_message_callback=lambda ch, method, props, body:
                    handle_delivery(ch, method, props, body, queue, handler),
                auto_ack=False,             # always acknowledge manually
            )
            log(f"consumer connected, waiting on {queue}")
            channel.start_consuming()
        except Exception as error:
            log(f"consumer {queue} problem: {error!r}; retrying in 5 s")
            time.sleep(5)
        finally:
            if connection is not None and connection.is_open:
                try:
                    connection.close()
                except Exception:
                    pass


def start_consumer(queue, handler):
    """handler(conn, event) must be IDEMPOTENT: the same event can arrive twice."""
    threading.Thread(target=_consume_loop, args=(queue, handler), daemon=True, name=queue).start()
