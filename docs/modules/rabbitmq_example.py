import json

import pika

from testcontainers.community.rabbitmq import RabbitMqContainer


def basic_example():
    with (
        RabbitMqContainer("rabbitmq:4-alpine") as rabbitmq,
        pika.BlockingConnection(rabbitmq.get_connection_params()) as connection,
    ):
        channel = connection.channel()
        exchange = "test_exchange"
        routing_key = "test.message"

        channel.exchange_declare(exchange=exchange, exchange_type="direct")
        queue = channel.queue_declare(queue="", exclusive=True).method.queue
        channel.queue_bind(exchange=exchange, queue=queue, routing_key=routing_key)

        payload = {"content": "Hello, RabbitMQ!"}
        channel.confirm_delivery()
        channel.basic_publish(
            exchange=exchange,
            routing_key=routing_key,
            body=json.dumps(payload),
            properties=pika.BasicProperties(content_type="application/json"),
            mandatory=True,
        )

        delivery, _, body = channel.basic_get(queue)
        assert delivery is not None, "Expected a message on the bound queue"
        received = json.loads(body)
        assert received == payload
        channel.basic_ack(delivery_tag=delivery.delivery_tag)
        print(f"Received: {received['content']}")


if __name__ == "__main__":
    basic_example()
