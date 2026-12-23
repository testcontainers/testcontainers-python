import atexit
import contextlib
import io
import pathlib
import sys
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from os import PathLike
from socket import socket
from threading import RLock
from types import TracebackType
from typing import TYPE_CHECKING, Any, BinaryIO, Optional, TypedDict, Union

import docker.errors
from docker import version
from docker.errors import APIError
from docker.models.containers import ExecResult
from docker.types import EndpointConfig
from dotenv import dotenv_values
from typing_extensions import Self, assert_never

from testcontainers.core.config import ConnectionMode
from testcontainers.core.config import testcontainers_config as c
from testcontainers.core.docker_client import DockerClient
from testcontainers.core.exceptions import ContainerConnectException, ContainerStartException
from testcontainers.core.inspect import ContainerInspectInfo
from testcontainers.core.labels import LABEL_SESSION_ID, SESSION_ID
from testcontainers.core.network import Network
from testcontainers.core.transferable import Transferable, TransferSpec, build_transfer_tar
from testcontainers.core.utils import is_arm, setup_logger
from testcontainers.core.wait_strategies import LogMessageWaitStrategy
from testcontainers.core.waiting_utils import WaitStrategy

if TYPE_CHECKING:
    from docker.models.containers import Container
    from typing_extensions import Buffer

logger = setup_logger(__name__)


class _ArchiveReader(io.RawIOBase):
    """Expose Docker's archive chunks as a sequential file for tarfile."""

    def __init__(self, chunks: Iterator[bytes]) -> None:
        self._chunks = filter(None, chunks)
        self._pending = memoryview(b"")

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: "Buffer", /) -> int:
        view = memoryview(buffer).cast("B")
        if view and not self._pending:
            self._pending = memoryview(next(self._chunks, b""))
        size = min(len(view), len(self._pending))
        view[:size] = self._pending[:size]
        self._pending = self._pending[size:]
        return size


class Mount(TypedDict):
    bind: str
    mode: str


class BytesExecResult(ExecResult):
    exit_code: int | None
    output: bytes


@dataclass(frozen=True)
class ExecConfig:
    """Configuration for a command executed inside a running container.

    Backend-agnostic data carrier. Only `command` is required, and every other field
    defaults to `None`/`False`.

    `command` accepts either an argv `list[str]` or a `str`. Both are forwarded untouched.
    """

    command: Union[str, list[str]]
    user: Optional[str] = None
    environment: Optional[dict[str, str]] = None
    workdir: Optional[Union[str, PathLike[str]]] = None
    privileged: bool = False

    def to_exec_run_kwargs(self) -> dict[str, Any]:
        """Yield the kwargs-dict equivalent for a `docker-py` `exec_run()` call."""

        return {
            "cmd": self.command,
            "user": self.user or "",
            "environment": self.environment,
            "workdir": str(self.workdir) if self.workdir is not None else None,
            "privileged": self.privileged,
        }


class DockerContainer:
    """

    Basic container object to spin up Docker instances.

    Args:
        image: The name of the image to start.
        docker_client_kw: Dictionary with arguments that will be passed to the docker.DockerClient init.
        command: Optional execution command for the container.
        name: Optional name for the container.
        ports: Ports to be exposed by the container. The port number will be automatically assigned on the host, use :code:`get_exposed_port(PORT)` method to get the port number on the host.
        volumes: Volumes to mount into the container. Each entry should be a tuple with three values: host path, container path and mode (default 'ro').
        network: Optional network to connect the container to.
        network_aliases: Optional list of aliases for the container in the network.

    .. doctest::

        >>> from testcontainers.core.container import DockerContainer
        >>> from testcontainers.core.waiting_utils import wait_for_logs

        >>> with DockerContainer("hello-world") as container:
        ...    delay = wait_for_logs(container, "Hello from Docker!")
    """

    def __init__(
        self,
        image: str,
        docker_client_kw: Optional[dict[str, Any]] = None,
        command: Optional[str] = None,
        env: Optional[dict[str, str]] = None,
        name: Optional[str] = None,
        ports: Optional[list[int]] = None,
        volumes: Optional[list[tuple[str, str, str]]] = None,
        network: Optional[Network] = None,
        network_aliases: Optional[list[str]] = None,
        _wait_strategy: Optional[WaitStrategy] = None,
        transferables: Optional[list[TransferSpec]] = None,
        **kwargs: Any,
    ) -> None:
        self.env = env or {}

        self.ports: dict[str, Optional[int]] = {}
        if ports:
            self.with_exposed_ports(*ports)

        self.volumes: dict[str, Mount] = {}
        if volumes:
            for vol in volumes:
                self.with_volume_mapping(*vol)

        self.tmpfs: dict[str, str] = {}
        self.image = c.hub_image_name_prefix + image
        self._docker = DockerClient(**(docker_client_kw or {}))
        self._container: Optional[Container] = None
        self._command: Optional[Union[str, list[str]]] = command
        self._name = name
        self._network: Optional[Network] = None
        if network is not None:
            self.with_network(network)

        self._network_aliases: Optional[list[str]] = None
        if network_aliases:
            self.with_network_aliases(*network_aliases)

        self._kwargs = kwargs
        self._wait_strategy: Optional[WaitStrategy] = _wait_strategy
        self._cached_container_info: Optional[ContainerInspectInfo] = None

        self._transferable_specs: list[TransferSpec] = []
        if transferables:
            for t in transferables:
                self.with_copy_into_container(*t)

    def with_env(self, key: str, value: str) -> Self:
        self.env[key] = value
        return self

    def with_envs(self, **variables: str) -> Self:
        self.env.update(variables)
        return self

    def with_env_file(self, env_file: Union[str, PathLike[str]]) -> Self:
        env_values = dotenv_values(env_file)
        for key, value in env_values.items():
            assert value is not None
            self.with_env(key, value)
        return self

    def with_bind_ports(self, container: Union[str, int], host: Optional[Union[str, int]] = None) -> Self:
        """
        Bind container port to host port

        :param container: container port
        :param host: host port

        :doctest:

        >>> from testcontainers.core.container import DockerContainer
        >>> container = DockerContainer("nginx")
        >>> container = container.with_bind_ports("8080/tcp", 8080)
        >>> container = container.with_bind_ports("8081/tcp", 8081)

        """
        container = str(container)
        host_protocol = ""
        host_port: Optional[int] = None

        # normalize the host port to fit the typing protocol and podman api
        if isinstance(host, int):
            host_port = host
        elif host:
            host_port_str, _, host_protocol = host.partition("/")
            try:
                host_port = int(host_port_str)
            except ValueError:
                raise APIError(f"Host port '{host_port_str}' of '{host}' is not an integer.") from None

        if host_protocol:
            container_port, _, container_protocol = container.partition("/")
            if not container_protocol:
                container = f"{container_port}/{host_protocol}"
            elif container_protocol != host_protocol:
                raise APIError(f"Container protocol {container_protocol} does not match host protocol {host_protocol}")

        self.ports[container] = host_port
        return self

    def with_exposed_ports(self, *ports: Union[str, int]) -> Self:
        """
        Expose ports from the container without binding them to the host.

        :param ports: ports to expose

        :doctest:

        >>> from testcontainers.core.container import DockerContainer
        >>> container = DockerContainer("nginx")
        >>> container = container.with_exposed_ports("8080/tcp", "8081/tcp")

        """

        for port in ports:
            self.ports[str(port)] = None
        return self

    def with_network(self, network: Network) -> Self:
        self._network = network
        return self

    def with_network_aliases(self, *aliases: str) -> Self:
        self._network_aliases = list(aliases)
        return self

    def with_kwargs(self, **kwargs: Any) -> Self:
        self._kwargs = kwargs
        return self

    def maybe_emulate_amd64(self) -> Self:
        if is_arm():
            return self.with_kwargs(platform="linux/amd64")
        return self

    def waiting_for(self, strategy: WaitStrategy) -> Self:
        """Set a wait strategy to be used after container start."""
        self._wait_strategy = strategy
        return self

    def start(self) -> Self:
        if not c.ryuk_disabled and self.image != c.ryuk_image:
            logger.debug("Creating Ryuk container")
            Reaper.get_instance()
        logger.info("Pulling image %s", self.image)
        docker_client = self.get_docker_client()
        self._configure()

        network_kwargs = (
            {
                "network": self._network.name,
                "networking_config": {
                    self._network.name: EndpointConfig(version.__version__, aliases=self._network_aliases)
                },
            }
            if self._network
            else {}
        )

        self._container = docker_client.create(
            self.image,
            command=self._command,
            environment=self.env,
            ports=self.ports,
            name=self._name,
            # dict is invariant: expanding fields explicitly lets mypy verify each value type.
            volumes={host: {"bind": mount["bind"], "mode": mount["mode"]} for host, mount in self.volumes.items()},
            tmpfs=self.tmpfs,
            **{**network_kwargs, **self._kwargs},
        )

        for t in self._transferable_specs:
            self._transfer_into_container(*t)

        docker_client.start(self._container)

        if self._wait_strategy is not None:
            try:
                self._wait_strategy.wait_until_ready(self)
            except TimeoutError as ex:
                if hasattr(ex, "add_note"):
                    ex.add_note(self._container.logs().decode())
                raise ex

        logger.info("Container started: %s", self._container.short_id)

        return self

    def stop(self, force: bool = True, delete_volume: bool = True) -> None:
        if self._container:
            self._container.remove(force=force, v=delete_volume)
        self.get_docker_client().client.close()

    def __enter__(self) -> Self:
        try:
            return self.start()
        except:  # noqa: E722, RUF100
            self.__exit__(*sys.exc_info())
            raise

    def __exit__(
        self, exc_type: Optional[type[BaseException]], exc_val: Optional[BaseException], exc_tb: Optional[TracebackType]
    ) -> None:
        self.stop()

    def get_container_id(self) -> str:
        if self._container is None or self._container.id is None:
            raise ContainerStartException("Container is not started")
        return self._container.id

    def get_container_host_ip(self) -> str:
        connection_mode: ConnectionMode
        connection_mode = self.get_docker_client().get_connection_mode()

        if connection_mode == ConnectionMode.docker_host:
            return self.get_docker_client().host()
        elif connection_mode == ConnectionMode.gateway_ip:
            return self.get_docker_client().gateway_ip(self.get_container_id())
        elif connection_mode == ConnectionMode.bridge_ip:
            return self.get_docker_client().bridge_ip(self.get_container_id())
        else:
            # ensure that we covered all possible connection_modes
            assert_never(connection_mode)

    def get_exposed_port(self, port: int) -> int:
        from testcontainers.core.wait_strategies import ContainerStatusWaitStrategy as C

        C().wait_until_ready(self)
        return self._get_exposed_port(port)

    def _get_exposed_port(self, port: int) -> int:
        if self.get_docker_client().get_connection_mode().use_mapped_port:
            return int(self.get_docker_client().port(self.get_container_id(), port))
        return port

    def with_command(self, command: Union[str, list[str]]) -> Self:
        self._command = command
        return self

    def with_name(self, name: str) -> Self:
        self._name = name
        return self

    def with_volume_mapping(self, host: Union[str, PathLike[str]], container: str, mode: str = "ro") -> Self:
        mapping: Mount = {"bind": container, "mode": mode}
        self.volumes[str(host)] = mapping
        return self

    def with_tmpfs_mount(self, container_path: str, size: Optional[str] = None) -> Self:
        """Mount a tmpfs volume on the container.

        :param container_path: Container path to mount tmpfs on (e.g., '/data')
        :param size: Optional size limit (e.g., '256m', '1g'). If None, unbounded.
        :return: Self for chaining
        """
        self.tmpfs[container_path] = size or ""
        return self

    def get_wrapped_container(self) -> "Container":
        if self._container is None:
            raise ContainerStartException("Container is not started")
        return self._container

    def get_docker_client(self) -> DockerClient:
        """
        :meta private:
        """
        return self._docker

    def get_logs(self) -> tuple[bytes, bytes]:
        if not self._container:
            raise ContainerStartException("Container should be started before getting logs")
        return self._container.logs(stderr=False), self._container.logs(stdout=False)

    def reload(self) -> None:
        """Reload container information for compatibility with wait strategies."""
        if self._container:
            self._container.reload()

    @property
    def status(self) -> str:
        """Get container status for compatibility with wait strategies."""
        if not self._container:
            return "not_started"
        return self._container.status

    def exec(self, command: Union[str, list[str], ExecConfig]) -> BytesExecResult:
        if not self._container:
            raise ContainerStartException("Container should be started before executing a command")
        config = command if isinstance(command, ExecConfig) else ExecConfig(command=command)
        result = self._container.exec_run(**config.to_exec_run_kwargs())
        assert isinstance(result.output, bytes)
        return BytesExecResult(result[0], result[1])

    def wait(self) -> int:
        """Wait for the container to stop and return its exit code."""
        if not self._container:
            raise ContainerStartException("Container should be started before waiting")
        result = self._container.wait()
        return int(result["StatusCode"])

    def get_container_info(self) -> Optional[ContainerInspectInfo]:
        """Get container information via docker inspect (lazy loaded).

        Returns:
            Container inspect information or None if container is not started.
        """
        if self._cached_container_info is not None:
            return self._cached_container_info

        if not self._container or self._container.id is None:
            return None

        try:
            self._cached_container_info = self.get_docker_client().get_container_inspect_info(self._container.id)

        except Exception as e:
            logger.warning(f"Failed to get container info for {self._container.id}: {e}")
            self._cached_container_info = None

        return self._cached_container_info

    def _configure(self) -> None:
        # placeholder if subclasses want to define this and use the default start method
        pass

    def with_copy_into_container(
        self, transferable: Transferable, destination_in_container: str, mode: int = 0o644
    ) -> Self:
        self._transferable_specs.append((transferable, destination_in_container, mode))
        return self

    def copy_into_container(self, transferable: Transferable, destination_in_container: str, mode: int = 0o644) -> None:
        return self._transfer_into_container(transferable, destination_in_container, mode)

    def _transfer_into_container(self, transferable: Transferable, destination_in_container: str, mode: int) -> None:
        if not self._container:
            raise ContainerStartException("Container must be started before transferring files")

        data = build_transfer_tar(transferable, destination_in_container, mode)
        if not self._container.put_archive(path="/", data=data):
            raise OSError(f"Failed to put archive into container at {destination_in_container}")

    def copy_from_container(self, source_in_container: str, destination_on_host: pathlib.Path) -> None:
        if not self._container:
            raise ContainerStartException("Container must be started before copying files")

        tar_stream, _ = self._container.get_archive(source_in_container)

        with tarfile.open(fileobj=io.BytesIO(b"".join(tar_stream))) as tar:
            for member in tar.getmembers():
                extracted = tar.extractfile(member)
                if extracted is not None:
                    destination_on_host.write_bytes(extracted.read())

    def copy_file_from_container_to(self, source_in_container: str, destination: BinaryIO) -> None:
        """Copy one regular file into an open binary stream at its current position.

        Leave the destination open. A failed transfer can leave partial output.
        """
        chunk_size = 64 * 1024
        chunks, _ = self.get_wrapped_container().get_archive(source_in_container, chunk_size=chunk_size)
        try:
            with io.BufferedReader(_ArchiveReader(chunks)) as reader, tarfile.open(fileobj=reader, mode="r|") as tar:
                member = tar.next()
                if member is None or not member.isfile():
                    raise ValueError(f"Expected a regular file at {source_in_container!r}")
                extracted = tar.extractfile(member)
                assert extracted is not None
                with extracted:
                    while block := extracted.read(chunk_size):
                        remaining = memoryview(block)
                        while remaining:
                            written = destination.write(remaining)
                            if not written:
                                raise OSError("Destination stream made no progress writing file data")
                            remaining = remaining[written:]
        finally:
            close = getattr(chunks, "close", None)
            if close is not None:
                close()


class Reaper:
    """
    :meta private:
    """

    _instance: "Optional[Reaper]" = None
    _container: Optional[DockerContainer] = None
    _socket: Optional[socket] = None
    # Reentrant so that a nested get_instance() on the same thread, while Ryuk itself
    # is starting, behaves as it did before the lock instead of deadlocking.
    _lock = RLock()

    @classmethod
    def get_instance(cls) -> "Reaper":
        if Reaper._instance is None:
            with Reaper._lock:
                if Reaper._instance is None:
                    Reaper._instance = Reaper._create_instance()

        return Reaper._instance

    @classmethod
    def delete_instance(cls) -> None:
        container = Reaper._container
        try:
            if Reaper._socket is not None:
                Reaper._socket.close()

            if container is not None and container._container is not None:
                try:
                    container.stop()
                except docker.errors.NotFound:
                    pass
                except APIError as e:
                    # Ryuk runs with auto_remove, so if it died Docker may already be removing it (409).
                    if e.status_code != 409:
                        raise
        finally:
            # Reset whatever stop() did, so get_instance() creates a new reaper instead of returning a dead one.
            Reaper._socket = None
            Reaper._container = None
            Reaper._instance = None

    @classmethod
    def _create_instance(cls) -> "Reaper":
        logger.debug(f"Creating new Reaper for session: {SESSION_ID}")

        Reaper._container = (
            DockerContainer(c.ryuk_image)
            .with_name(f"testcontainers-ryuk-{SESSION_ID}")
            .with_exposed_ports(8080)
            .with_volume_mapping(c.ryuk_docker_socket, "/var/run/docker.sock", "rw")
            .with_kwargs(privileged=c.ryuk_privileged, auto_remove=True)
            .with_env("RYUK_RECONNECTION_TIMEOUT", c.ryuk_reconnection_timeout)
            .waiting_for(LogMessageWaitStrategy(r".*Started").with_startup_timeout(20))
            .start()
        )
        rc = Reaper._container
        assert rc is not None

        container_host = rc.get_container_host_ip()
        container_port = int(rc.get_exposed_port(8080))

        if not container_host or not container_port:
            rcc = rc._container
            assert rcc
            raise ContainerConnectException(
                f"Could not obtain network details for {rcc.id}. Host: {container_host} Port: {container_port}"
            )

        last_connection_exception: Optional[Exception] = None
        for _ in range(50):
            try:
                s = socket()
                Reaper._socket = s
                s.settimeout(1)
                s.connect((container_host, container_port))
                s.sendall(f"label={LABEL_SESSION_ID}={SESSION_ID}\r\n".encode())
                with s.makefile("rb") as reply:
                    if reply.readline(5) not in (b"ACK\n", b"ACK\r\n"):
                        raise ConnectionError("Ryuk did not acknowledge registration")
                last_connection_exception = None
                break
            except (ConnectionRefusedError, OSError) as e:
                if Reaper._socket is not None:
                    with contextlib.suppress(Exception):
                        Reaper._socket.close()
                    Reaper._socket = None
                last_connection_exception = e

                from time import sleep

                sleep(0.5)
        if last_connection_exception:
            raise last_connection_exception

        Reaper._instance = Reaper()
        atexit.register(Reaper.delete_instance)

        return Reaper._instance
