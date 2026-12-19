import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from azure.servicebus import ServiceBusClient, ServiceBusMessage

from testcontainers.community.mssql import SqlServerContainer
from testcontainers.community.servicebus import ServiceBusContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.network import Network

CUSTOM_QUEUE_CONFIG = Path(__file__).parent / "custom-queue-config.json"
LICENSE_AGREEMENT_NOT_ACCEPTED = r"The image '.+' requires you to accept a license agreement\."


def send_and_receive(servicebus: ServiceBusContainer, queue_name: str) -> str:
    with ServiceBusClient.from_connection_string(servicebus.get_connection_string()) as client:
        with client.get_queue_sender(queue_name) as sender:
            sender.send_messages(ServiceBusMessage("Hello, Service Bus!"))
        with client.get_queue_receiver(queue_name, max_wait_time=10) as receiver:
            [message] = receiver.receive_messages(max_message_count=1)
            receiver.complete_message(message)
            return str(message)


def test_default_mssql_container():
    with ServiceBusContainer().with_accept_license_agreement() as servicebus:
        assert send_and_receive(servicebus, "queue.1") == "Hello, Service Bus!"

        owned_network = servicebus._owned_network
        owned_mssql_container = servicebus._owned_mssql_container
        assert owned_network is not None
        assert owned_mssql_container is not None

    # The SQL Server container and the network created on start are removed on stop.
    docker = owned_mssql_container.get_docker_client().client
    assert not docker.containers.list(all=True, filters={"id": owned_mssql_container.get_container_id()})
    assert not docker.networks.list(names=[owned_network.name])


@pytest.fixture(scope="module")
def mssql() -> Iterator[tuple[Network, SqlServerContainer]]:
    with Network() as network:
        container = (
            SqlServerContainer(ServiceBusContainer.DEFAULT_MSSQL_IMAGE)
            .with_network(network)
            .with_network_aliases(ServiceBusContainer.DATABASE_NETWORK_ALIAS)
        )
        with container:
            yield network, container


def test_existing_mssql_container(mssql: tuple[Network, SqlServerContainer]):
    network, container = mssql
    servicebus = (
        ServiceBusContainer()
        .with_accept_license_agreement()
        # The password is SqlServerContainer's
        .with_mssql_container(network, container, ServiceBusContainer.DATABASE_NETWORK_ALIAS)
    )
    with servicebus:
        assert send_and_receive(servicebus, "queue.1") == "Hello, Service Bus!"

    # A SQL Server container that was already running is left running.
    container.reload()
    assert container.status == "running"


@pytest.mark.parametrize(
    "config",
    [
        pytest.param(CUSTOM_QUEUE_CONFIG, id="path"),
        pytest.param(json.loads(CUSTOM_QUEUE_CONFIG.read_text()), id="dict"),
    ],
)
def test_custom_config(mssql: tuple[Network, SqlServerContainer], config):
    network, container = mssql
    servicebus = (
        ServiceBusContainer()
        .with_accept_license_agreement()
        .with_mssql_container(network, container, ServiceBusContainer.DATABASE_NETWORK_ALIAS, container.password)
        .with_config(config)
    )
    with servicebus:
        assert send_and_receive(servicebus, "custom-queue.1") == "Hello, Service Bus!"


def test_connection_string():
    servicebus = ServiceBusContainer()
    servicebus.get_container_host_ip = lambda: "localhost"
    servicebus.get_exposed_port = lambda port: {5672: 32768, 5300: 32769}[port]

    assert servicebus.get_connection_string() == (
        "Endpoint=sb://localhost:32768/;SharedAccessKeyName=RootManageSharedAccessKey;"
        "SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true"
    )
    assert servicebus.get_http_connection_string() == (
        "Endpoint=sb://localhost:32769/;SharedAccessKeyName=RootManageSharedAccessKey;"
        "SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true"
    )


def test_without_accepting_license_agreement_raises():
    with pytest.raises(ValueError, match=LICENSE_AGREEMENT_NOT_ACCEPTED):
        ServiceBusContainer().start()


def test_with_license_agreement_declined_raises():
    with pytest.raises(ValueError, match=LICENSE_AGREEMENT_NOT_ACCEPTED):
        ServiceBusContainer().with_accept_license_agreement(False).start()


def test_mssql_container_without_password_raises():
    sql_server = DockerContainer(ServiceBusContainer.DEFAULT_MSSQL_IMAGE)
    with pytest.raises(ValueError, match="password is required"):
        ServiceBusContainer().with_mssql_container(Network(), sql_server, "database-container")
