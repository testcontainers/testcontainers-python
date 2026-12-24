#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.
import json
import os
from pathlib import Path
from typing import Any, Optional, Union

from typing_extensions import Self

from testcontainers.community.mssql import SqlServerContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.network import Network
from testcontainers.core.wait_strategies import CompositeWaitStrategy, HttpWaitStrategy, LogMessageWaitStrategy


class ServiceBusContainer(DockerContainer):
    """
    Azure Service Bus emulator container.

    The emulator stores its state in SQL Server. Unless one is set with ``with_mssql_container()``, a SQL Server
    container and a network are created on start and removed on stop.

    The emulator ships a default configuration (``queue.1``, ``topic.1`` with ``subscription.1``). Use
    ``with_config()`` to replace it.

    The `license <https://github.com/Azure/azure-service-bus-emulator-installer/blob/main/EMULATOR_EULA.txt>`_
    must be accepted with ``with_accept_license_agreement()``.

    Example:

        .. doctest::

            >>> from azure.servicebus import ServiceBusClient, ServiceBusMessage
            >>> from testcontainers.community.servicebus import ServiceBusContainer

            >>> with ServiceBusContainer().with_accept_license_agreement() as servicebus:
            ...     with ServiceBusClient.from_connection_string(servicebus.get_connection_string()) as client:
            ...         with client.get_queue_sender("queue.1") as sender:
            ...             sender.send_messages(ServiceBusMessage("Hello, Service Bus!"))
            ...         with client.get_queue_receiver("queue.1", max_wait_time=5) as receiver:
            ...             [message] = receiver.receive_messages(max_message_count=1)
            ...             str(message)
            'Hello, Service Bus!'
    """

    SERVICEBUS_PORT = 5672
    SERVICEBUS_HTTP_PORT = 5300
    SERVICEBUS_NETWORK_ALIAS = "servicebus-container"
    DATABASE_NETWORK_ALIAS = "database-container"
    DEFAULT_MSSQL_IMAGE = "mcr.microsoft.com/mssql/server:2022-CU14-ubuntu-22.04"
    CONFIG_FILE_PATH = "/ServiceBus_Emulator/ConfigFiles/Config.json"

    _ACCEPT_LICENSE_AGREEMENT_ENV = "ACCEPT_EULA"

    def __init__(self, image: str = "mcr.microsoft.com/azure-messaging/servicebus-emulator:latest", **kwargs: Any):
        super().__init__(image, **kwargs)
        self.with_exposed_ports(self.SERVICEBUS_PORT, self.SERVICEBUS_HTTP_PORT)
        # The SQL Server container is ready before the emulator starts.
        self.with_env("SQL_WAIT_INTERVAL", "0")
        self.waiting_for(
            CompositeWaitStrategy(
                LogMessageWaitStrategy("Emulator Service is Successfully Up!"),
                HttpWaitStrategy(self.SERVICEBUS_HTTP_PORT, "/health"),
            )
        )
        self._mssql_container: Optional[DockerContainer] = None
        # Created and started by this container, so also stopped and removed by it.
        self._owned_network: Optional[Network] = None
        self._owned_mssql_container: Optional[DockerContainer] = None

    def with_accept_license_agreement(self, accept_license_agreement: bool = True) -> Self:
        """
        Accepts the Azure Service Bus emulator license agreement.

        See https://github.com/Azure/azure-service-bus-emulator-installer/blob/main/EMULATOR_EULA.txt.
        """
        return self.with_env(self._ACCEPT_LICENSE_AGREEMENT_ENV, "Y" if accept_license_agreement else "N")

    def with_mssql_container(
        self,
        network: Network,
        container: DockerContainer,
        network_alias: str,
        password: Optional[str] = None,
    ) -> Self:
        """
        Uses an existing SQL Server container instead of creating one.

        Both containers must be on ``network``. The SQL Server container is started with the emulator if it isn't
        running yet, in which case it is also stopped with it.

        Args:
            network: The network shared by both containers.
            container: The SQL Server container, as a :class:`~testcontainers.community.mssql.SqlServerContainer`
                or a plain :class:`~testcontainers.core.container.DockerContainer`.
            network_alias: The SQL Server container's alias on ``network``.
            password: The SQL Server ``sa`` password. Defaults to the container's ``password`` attribute
                (as set by :class:`~testcontainers.community.mssql.SqlServerContainer`).
        """
        password = password or getattr(container, "password", None)
        if not password:
            raise ValueError("The SQL Server password is required for a container without a `password` attribute")
        self._mssql_container = container
        return (
            self.with_network(network)
            .with_network_aliases(self.SERVICEBUS_NETWORK_ALIAS)
            .with_env("SQL_SERVER", network_alias)
            .with_env("MSSQL_SA_PASSWORD", password)
        )

    def with_config(self, config: Union[str, os.PathLike[str], dict[str, Any]]) -> Self:
        """
        Replaces the emulator's configuration (namespaces, queues, topics and subscriptions).

        The file is copied into the container before it starts, so it also works with a remote Docker daemon.
        See https://learn.microsoft.com/en-us/azure/service-bus-messaging/overview-emulator for its format.

        Args:
            config: The path to a ``Config.json`` file, or its content as a dict.
        """
        transferable = json.dumps(config).encode() if isinstance(config, dict) else Path(config)
        return self.with_copy_into_container(transferable, self.CONFIG_FILE_PATH)

    def start(self) -> Self:
        if self.env.get(self._ACCEPT_LICENSE_AGREEMENT_ENV) != "Y":
            raise ValueError(
                f"The image '{self.image}' requires you to accept a license agreement. "
                "Call with_accept_license_agreement() to accept it: "
                "https://github.com/Azure/azure-service-bus-emulator-installer/blob/main/EMULATOR_EULA.txt"
            )

        if self._mssql_container is None:
            self._owned_network = Network().create()
            mssql_container = (
                SqlServerContainer(self.DEFAULT_MSSQL_IMAGE)
                .with_network(self._owned_network)
                .with_network_aliases(self.DATABASE_NETWORK_ALIAS)
            )
            self.with_mssql_container(self._owned_network, mssql_container, self.DATABASE_NETWORK_ALIAS)

        assert self._mssql_container is not None
        if self._mssql_container._container is None:
            self._owned_mssql_container = self._mssql_container
            self._mssql_container.start()

        return super().start()

    def stop(self, force: bool = True, delete_volume: bool = True) -> None:
        super().stop(force, delete_volume)
        if self._owned_mssql_container is not None:
            self._owned_mssql_container.stop(force, delete_volume)
            self._owned_mssql_container = None
        if self._owned_network is not None:
            self._owned_network.remove()
            self._owned_network = None
            self._mssql_container = None

    def get_connection_string(self) -> str:
        """
        Returns the connection string for the Service Bus SDK clients (senders, receivers and processors).
        """
        return self._connection_string(self.SERVICEBUS_PORT)

    def get_http_connection_string(self) -> str:
        """
        Returns the connection string for the emulator's management endpoint (plain http).

        Intended for an administration client. The Python SDK's ``ServiceBusAdministrationClient`` always uses https,
        so it can't use it.
        """
        return self._connection_string(self.SERVICEBUS_HTTP_PORT)

    def _connection_string(self, port: int) -> str:
        host = self.get_container_host_ip()
        exposed_port = self.get_exposed_port(port)
        return (
            f"Endpoint=sb://{host}:{exposed_port}/;SharedAccessKeyName=RootManageSharedAccessKey;"
            "SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true"
        )
