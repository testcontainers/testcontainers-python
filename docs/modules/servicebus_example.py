from azure.servicebus import ServiceBusClient, ServiceBusMessage

from testcontainers.community.mssql import SqlServerContainer
from testcontainers.community.servicebus import ServiceBusContainer
from testcontainers.core.network import Network


def send_and_receive(connection_string: str, queue_name: str) -> None:
    with ServiceBusClient.from_connection_string(connection_string) as client:
        with client.get_queue_sender(queue_name) as sender:
            sender.send_messages(ServiceBusMessage("Hello, Service Bus!"))
            print(f"Sent a message to {queue_name}")

        with client.get_queue_receiver(queue_name, max_wait_time=5) as receiver:
            for message in receiver.receive_messages(max_message_count=1):
                print(f"Received: {message}")
                receiver.complete_message(message)


def basic_example():
    # Starts a SQL Server container for the emulator, and uses the emulator's default configuration
    with ServiceBusContainer().with_accept_license_agreement() as servicebus:
        send_and_receive(servicebus.get_connection_string(), "queue.1")


def custom_config_example():
    config = {
        "UserConfig": {
            "Namespaces": [{"Name": "sbemulatorns", "Queues": [{"Name": "orders"}], "Topics": []}],
            "Logging": {"Type": "File"},
        }
    }
    with ServiceBusContainer().with_accept_license_agreement().with_config(config) as servicebus:
        send_and_receive(servicebus.get_connection_string(), "orders")


def existing_sql_server_example():
    # Reuses a SQL Server container you manage, e.g. to share it between several emulators
    with Network() as network:
        sql_server = (
            SqlServerContainer(ServiceBusContainer.DEFAULT_MSSQL_IMAGE)
            .with_network(network)
            .with_network_aliases("database-container")
        )
        with sql_server:
            servicebus = (
                ServiceBusContainer()
                .with_accept_license_agreement()
                .with_mssql_container(network, sql_server, "database-container")
            )
            with servicebus:
                send_and_receive(servicebus.get_connection_string(), "queue.1")


if __name__ == "__main__":
    basic_example()
    custom_config_example()
    existing_sql_server_example()
