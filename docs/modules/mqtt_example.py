from queue import Queue
from threading import Event

import paho.mqtt.client as mqtt

from testcontainers.community.mqtt import MosquittoContainer


def basic_example():
    topic = "test/topic"
    message = "Hello, MQTT!"
    subscribed = Event()
    received = Queue()

    def on_connect(client, userdata, flags, reason_code, properties):
        if not reason_code.is_failure:
            client.subscribe(topic, qos=1)

    def on_subscribe(client, userdata, mid, reason_codes, properties):
        if all(not code.is_failure for code in reason_codes):
            subscribed.set()

    def on_message(client, userdata, msg):
        received.put(msg.payload.decode())

    with MosquittoContainer() as broker:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.on_connect = on_connect
        client.on_subscribe = on_subscribe
        client.on_message = on_message
        client.connect(broker.get_container_host_ip(), broker.get_exposed_port(broker.MQTT_PORT))
        client.loop_start()
        try:
            if not subscribed.wait(timeout=5):
                raise TimeoutError(f"Could not subscribe to {topic}")
            client.publish(topic, message, qos=1)
            print(f"Received on {topic}: {received.get(timeout=5)}")
        finally:
            client.disconnect()
            client.loop_stop()


if __name__ == "__main__":
    basic_example()
