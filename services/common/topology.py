"""The RabbitMQ layout of the whole system, in one place.

   publishers --> exchange "grocery.events" (topic) --> one durable queue per service
                                                         |
                                  rejected / failed too often --> "grocery.dlx" --> <service>.dlq

Every service declares ALL of it at startup. Declaring is idempotent, and it means the
queues exist no matter which service starts first (an event published while a queue
does not exist yet would otherwise be dropped by the broker)."""

EXCHANGE = "grocery.events"
DEAD_LETTER_EXCHANGE = "grocery.dlx"

# queue name -> routing keys it receives
QUEUES = {
    "list-service.q": ["user.deleted"],
    "item-service.q": ["list.*", "member.*", "recipe.*", "user.deleted"],
    "notification-service.q": ["member.added", "user.deleted"],
    "recipe-service.q": ["list.deleted"],
}


def dead_letter_queue(queue):
    return queue.replace(".q", ".dlq")


def declare_topology(channel):
    channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    channel.exchange_declare(exchange=DEAD_LETTER_EXCHANGE, exchange_type="direct", durable=True)
    for queue, routing_keys in QUEUES.items():
        channel.queue_declare(
            queue=queue,
            durable=True,
            arguments={
                "x-dead-letter-exchange": DEAD_LETTER_EXCHANGE,
                "x-dead-letter-routing-key": queue,
            },
        )
        for key in routing_keys:
            channel.queue_bind(queue=queue, exchange=EXCHANGE, routing_key=key)
        dlq = dead_letter_queue(queue)
        channel.queue_declare(queue=dlq, durable=True)
        channel.queue_bind(queue=dlq, exchange=DEAD_LETTER_EXCHANGE, routing_key=queue)
