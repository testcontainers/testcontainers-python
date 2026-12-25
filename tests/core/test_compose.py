import json
import logging
import subprocess
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from re import split
from threading import Thread
from time import sleep
from typing import Any, Optional, Union
from urllib.request import Request, urlopen

import pytest
from pytest_mock import MockerFixture

from testcontainers.compose import ComposeContainer, DockerCompose
from testcontainers.core.docker_client import is_podman
from testcontainers.core.exceptions import ContainerIsNotRunning, NoSuchPortExposed
from testcontainers.core.wait_strategies import HttpWaitStrategy, PortWaitStrategy
from testcontainers.core.waiting_utils import WaitStrategy

FIXTURES = Path(__file__).parent.joinpath("compose_fixtures")

_skip_if_podman_port_range = pytest.mark.skipif(
    is_podman(),
    reason="Podman does not support published port ranges (e.g. '5000-5999')",
)


def test_compose_no_file_name():
    basic = DockerCompose(context=FIXTURES / "basic")
    assert basic.compose_file_name is None


def test_compose_str_file_name():
    basic = DockerCompose(context=FIXTURES / "basic", compose_file_name="docker-compose.yaml")
    assert basic.compose_file_name == ["docker-compose.yaml"]


def test_compose_list_file_name():
    basic = DockerCompose(context=FIXTURES / "basic", compose_file_name=["docker-compose.yaml"])
    assert basic.compose_file_name == ["docker-compose.yaml"]


def test_compose_stop():
    basic = DockerCompose(context=FIXTURES / "basic")
    basic.stop()


def test_compose_start_stop():
    basic = DockerCompose(context=FIXTURES / "basic")
    basic.start()
    basic.stop()


def test_start_stop_multiple():
    """Start and stop multiple containers individually."""

    # Create two DockerCompose instances from the same file, one service each.
    dc_a = DockerCompose(context=FIXTURES / "basic_multiple", services=["alpine1"])
    dc_b = DockerCompose(context=FIXTURES / "basic_multiple", services=["alpine2"])

    # After starting the first instance, alpine1 should be running
    dc_a.start()
    dc_a.get_container("alpine1")  # Raises if it isn't running
    dc_b.get_container("alpine1")  # Raises if it isn't running

    # Both instances report the same number of containers
    assert len(dc_a.get_containers()) == 1
    assert len(dc_b.get_containers()) == 1

    # Although alpine1 is running, alpine2 has not started yet.
    with pytest.raises(ContainerIsNotRunning):
        dc_a.get_container("alpine2")
    with pytest.raises(ContainerIsNotRunning):
        dc_b.get_container("alpine2")

    # After starting the second instance, alpine2 should also be running
    dc_b.start()
    dc_a.get_container("alpine2")  # No longer raises
    dc_b.get_container("alpine2")  # No longer raises
    assert len(dc_a.get_containers()) == 2
    assert len(dc_b.get_containers()) == 2

    # After stopping the first instance, alpine1 should no longer be running
    dc_a.stop()
    dc_a.get_container("alpine2")
    dc_b.get_container("alpine2")
    assert len(dc_a.get_containers()) == 1
    assert len(dc_b.get_containers()) == 1

    # alpine1 no longer running
    with pytest.raises(ContainerIsNotRunning):
        dc_a.get_container("alpine1")
    with pytest.raises(ContainerIsNotRunning):
        dc_b.get_container("alpine1")

    # Stop the second instance
    dc_b.stop()

    assert len(dc_a.get_containers()) == 0
    assert len(dc_b.get_containers()) == 0


def test_compose():
    """stream-of-consciousness e2e test"""
    basic = DockerCompose(context=FIXTURES / "basic")
    try:
        # first it does not exist
        containers = basic.get_containers(include_all=True)
        assert len(containers) == 0

        # then we create it and it exists
        basic.start()
        containers = basic.get_containers(include_all=True)
        assert len(containers) == 1
        containers = basic.get_containers()
        assert len(containers) == 1

        # test that get_container returns the same object, value assertions, etc
        from_all = containers[0]
        assert from_all.State == "running"
        assert from_all.Service == "alpine"

        by_name = basic.get_container("alpine")

        assert by_name.Name == from_all.Name
        assert by_name.Service == from_all.Service
        assert by_name.State == from_all.State
        assert by_name.ID == from_all.ID

        assert by_name.ExitCode == 0

        # what if you want to get logs after it crashes:
        basic.stop(down=False)

        with pytest.raises(ContainerIsNotRunning):
            assert basic.get_container("alpine") is None

        # what it looks like after it exits
        stopped = basic.get_container("alpine", include_all=True)
        assert stopped.State == "exited"
    finally:
        basic.stop()


def test_compose_logs():
    basic = DockerCompose(context=FIXTURES / "basic")
    with basic:
        sleep(1)  # generate some logs every 200ms
        stdout, stderr = basic.get_logs()
        container = basic.get_container()

    assert not stderr
    assert stdout
    lines = split(r"\r?\n", stdout)

    assert len(lines) > 5  # actually 10
    for line in lines[1:]:
        # either the line is blank or the first column (|-separated) contains the service name
        # this is a safe way to split the string
        # docker changes the prefix between versions 24 and 25
        assert not line or container.Service in next(iter(line.split("|")))


def test_compose_volumes(caplog):
    _file_in_volume = "/var/lib/example/data/hello"
    volumes = DockerCompose(context=FIXTURES / "basic_volume", keep_volumes=True)
    with volumes:
        stdout, stderr, exitcode = volumes.exec_in_container(
            ["/bin/sh", "-c", f"echo hello > {_file_in_volume}"], "alpine"
        )
    assert exitcode == 0

    # execute another time to confirm the file is still there, but we're not keeping the volumes this time
    volumes.keep_volumes = False
    with volumes:
        stdout, _stderr, exitcode = volumes.exec_in_container(["cat", _file_in_volume], "alpine")
    assert exitcode == 0
    assert "hello" in stdout

    # third time we expect the file to be missing
    with caplog.at_level(
        logging.CRITICAL, logger="testcontainers.compose.compose"
    ):  # suppress expected error logs about missing volume
        with volumes, pytest.raises(subprocess.CalledProcessError):
            volumes.exec_in_container(["cat", _file_in_volume], "alpine")


# noinspection HttpUrlsUsage
def test_compose_ports():
    # fairly straight forward - can we get the right port to request it
    single = DockerCompose(context=FIXTURES / "port_single")
    with single:
        host, port = single.get_service_host_and_port()
        endpoint = f"http://{host}:{port}"
        single.wait_for(endpoint)
        code, response = fetch(Request(method="GET", url=endpoint))
        assert code == 200
        assert "<h1>" in response


# noinspection HttpUrlsUsage
@_skip_if_podman_port_range
def test_compose_multiple_containers_and_ports():
    """test for the logic encapsulated in 'one' function

    assert correctness of multiple logic
    """
    multiple = DockerCompose(context=FIXTURES / "port_multiple")
    with multiple:
        with pytest.raises(ContainerIsNotRunning) as e:
            multiple.get_container()
            e.match("get_container failed")
            e.match("not exactly 1 container")

        multiple.get_container("alpine")
        multiple.get_container("alpine2")

        a2p = multiple.get_service_port("alpine2")
        assert a2p is not None
        assert a2p > 0  # > 1024

        with pytest.raises(NoSuchPortExposed) as e:
            multiple.get_service_port("alpine")
            e.match("not exactly 1")
        with pytest.raises(NoSuchPortExposed) as e:
            multiple.get_container("alpine").get_publisher(by_host="example.com")
            e.match("not exactly 1")
        with pytest.raises(NoSuchPortExposed) as e:
            multiple.get_container("alpine").get_publisher(by_host="localhost")
            e.match("not exactly 1")

        try:
            # this fails when ipv6 is enabled and docker is forwarding for both 4 + 6
            multiple.get_container(service_name="alpine").get_publisher(by_port=81, prefer_ip_version="IPv6")
        except:  # noqa: E722
            pass

        ports = [
            (
                80,
                multiple.get_service_host(service_name="alpine", port=80),
                multiple.get_service_port(service_name="alpine", port=80),
            ),
            (
                81,
                multiple.get_service_host(service_name="alpine", port=81),
                multiple.get_service_port(service_name="alpine", port=81),
            ),
            (
                82,
                multiple.get_service_host(service_name="alpine", port=82),
                multiple.get_service_port(service_name="alpine", port=82),
            ),
        ]

        # test correctness of port lookup
        for target, host, mapped in ports:
            assert mapped, f"we have a mapped port for target port {target}"
            url = f"http://{host}:{mapped}"
            code, body = fetch(Request(method="GET", url=url))

            expected_code = {
                80: 200,
                81: 202,
                82: 204,
            }.get(code, None)

            if not expected_code:
                continue

            message = f"response '{body}' ({code}) from url {url} should have code {expected_code}"
            assert code == expected_code, message


# noinspection HttpUrlsUsage
def test_exec_in_container():
    """we test that we can manipulate a container via exec"""
    single = DockerCompose(context=FIXTURES / "port_single")
    with single:
        url = f"http://{single.get_service_host()}:{single.get_service_port()}"
        single.wait_for(url)

        # unchanged
        code, body = fetch(url)
        assert code == 200
        assert "test_exec_in_container" not in body

        # change it
        single.exec_in_container(
            command=["sh", "-c", 'echo "test_exec_in_container" > /usr/share/nginx/html/index.html']
        )

        # and it is changed
        code, body = fetch(url)
        assert code == 200
        assert "test_exec_in_container" in body


# noinspection HttpUrlsUsage
@_skip_if_podman_port_range
def test_exec_in_container_multiple():
    """same as above, except we exec into a particular service"""
    multiple = DockerCompose(context=FIXTURES / "port_multiple")
    with multiple:
        sn = "alpine2"  # service name
        host, port = multiple.get_service_host_and_port(service_name=sn)
        url = f"http://{host}:{port}"
        multiple.wait_for(url)

        # unchanged
        code, body = fetch(url)
        assert code == 200
        assert "test_exec_in_container" not in body

        # change it
        multiple.exec_in_container(
            command=["sh", "-c", 'echo "test_exec_in_container" > /usr/share/nginx/html/index.html'], service_name=sn
        )

        # and it is changed
        code, body = fetch(url)
        assert code == 200
        assert "test_exec_in_container" in body


CONTEXT_FIXTURES = [pytest.param(ctx, id=ctx.name) for ctx in FIXTURES.iterdir()]


@pytest.mark.parametrize("context", CONTEXT_FIXTURES)
def test_compose_config(context: Path, mocker: MockerFixture) -> None:
    compose = DockerCompose(context)
    run_command = mocker.spy(compose, "_run_command")
    expected_cmd = [*compose.compose_command_property, "config", "--format", "json"]

    received_config = compose.get_config()

    assert received_config
    assert isinstance(received_config, dict)
    assert "services" in received_config
    assert run_command.call_args.kwargs["cmd"] == expected_cmd


@pytest.mark.parametrize("context", CONTEXT_FIXTURES)
def test_compose_config_raw(context: Path, mocker: MockerFixture) -> None:
    compose = DockerCompose(context)
    run_command = mocker.spy(compose, "_run_command")
    expected_cmd = [
        *compose.compose_command_property,
        "config",
        "--format",
        "json",
        "--no-path-resolution",
        "--no-normalize",
        "--no-interpolate",
    ]

    received_config = compose.get_config(path_resolution=False, normalize=False, interpolate=False)

    assert received_config
    assert isinstance(received_config, dict)
    assert "services" in received_config
    assert run_command.call_args.kwargs["cmd"] == expected_cmd


def fetch(req: Union[Request, str]):
    if isinstance(req, str):
        req = Request(method="GET", url=req)
    with urlopen(req) as res:
        body = res.read().decode("utf-8")
        if 200 < res.getcode() >= 400:
            raise Exception(f"HTTP Error: {res.getcode()} - {res.reason}: {body}")
        return res.getcode(), body


@pytest.mark.parametrize(
    argnames="profiles, running, not_running",
    argvalues=[
        pytest.param(None, ["runs-always"], ["runs-profile-a", "runs-profile-b"], id="default"),
        pytest.param(
            ["profile-a"], ["runs-always", "runs-profile-a"], ["runs-profile-b"], id="one-additional-profile-via-str"
        ),
        pytest.param(
            ["profile-a", "profile-b"],
            ["runs-always", "runs-profile-a", "runs-profile-b"],
            [],
            id="all-profiles-explicitly",
        ),
    ],
)
def test_compose_profile_support(profiles: Optional[list[str]], running: list[str], not_running: list[str]):
    with DockerCompose(context=FIXTURES / "profile_support", profiles=profiles) as compose:
        for service in running:
            assert compose.get_container(service) is not None
        for service in not_running:
            with pytest.raises(ContainerIsNotRunning):
                compose.get_container(service)


@pytest.mark.parametrize(
    "docker_host_env, url, expected_url",
    [
        pytest.param("ssh://user@10.0.0.5", "0.0.0.0", "10.0.0.5", id="ssh_replaces_wildcard"),
        pytest.param("ssh://user@10.0.0.5", "127.0.0.1", "10.0.0.5", id="ssh_replaces_loopback"),
        pytest.param("ssh://user@10.0.0.5", "::", "10.0.0.5", id="ssh_replaces_ipv6_any"),
        pytest.param("ssh://user@10.0.0.5", "", "10.0.0.5", id="ssh_replaces_empty"),
        pytest.param("ssh://user@10.0.0.5", None, "10.0.0.5", id="ssh_replaces_none"),
        pytest.param("tcp://localhost:2375", "0.0.0.0", "0.0.0.0", id="non_ssh_keeps_original"),
    ],
)
def test_compose_normalize_rewrites_local_url_for_ssh_docker_host(
    monkeypatch: pytest.MonkeyPatch, docker_host_env: str, url: str, expected_url: str
) -> None:
    """When DOCKER_HOST is an SSH URL, normalize() should replace local addresses
    with the remote hostname — exercising the real get_docker_host_hostname() path."""
    from testcontainers.compose.compose import PublishedPortModel
    from testcontainers.core.config import testcontainers_config as tc_config

    monkeypatch.setenv("DOCKER_HOST", docker_host_env)
    monkeypatch.setattr(tc_config, "tc_properties_get_tc_host", lambda: None)

    model = PublishedPortModel(URL=url, TargetPort=80, PublishedPort=9999, Protocol="tcp")
    result = model.normalize()
    assert result.URL == expected_url
    assert result.PublishedPort == 9999


@pytest.mark.parametrize(
    "docker_on_path, podman_on_path, podman_detected, expected",
    [
        pytest.param(True, True, True, "docker", id="docker_wins_over_podman"),
        pytest.param(False, True, True, "podman", id="podman_when_no_docker_and_podman_daemon"),
        pytest.param(False, False, True, "docker", id="fallback_to_docker_when_no_podman_binary"),
    ],
)
def test_default_compose_binary(
    monkeypatch: pytest.MonkeyPatch,
    docker_on_path: bool,
    podman_on_path: bool,
    podman_detected: bool,
    expected: str,
) -> None:
    from testcontainers.compose import compose as compose_module

    paths = {
        "docker": "/usr/bin/docker" if docker_on_path else None,
        "podman": "/usr/bin/podman" if podman_on_path else None,
    }
    monkeypatch.setattr("testcontainers.compose.compose.shutil.which", lambda name: paths.get(name))
    monkeypatch.setattr(compose_module, "is_podman", lambda: podman_detected)

    assert compose_module._default_compose_binary() == expected


def test_container_info():
    """Test get_container_info functionality"""
    basic = DockerCompose(context=FIXTURES / "basic")
    with basic:
        container = basic.get_container("alpine")

        info = container.get_container_info()
        assert info is not None
        assert info.Id is not None
        assert info.Name is not None
        assert info.Image is not None

        assert info.State is not None
        assert info.State.Status == "running"
        assert info.State.Running is True
        assert info.State.Pid is not None

        assert info.Config is not None
        assert info.Config.Image is not None
        assert info.Config.Hostname is not None

        network_settings = info.get_network_settings()
        assert network_settings is not None
        assert network_settings.Networks is not None

        info2 = container.get_container_info()
        assert info is info2


def test_container_info_network_details():
    """Test network details in container info"""
    single = DockerCompose(context=FIXTURES / "port_single")
    with single:
        container = single.get_container()
        info = container.get_container_info()
        assert info is not None

        network_settings = info.get_network_settings()
        assert network_settings is not None

        if network_settings.Networks:
            # Test first network
            _network_name, network = next(iter(network_settings.Networks.items()))
            assert network.IPAddress is not None
            assert network.Gateway is not None
            assert network.NetworkID is not None


def test_container_info_none_when_no_docker_compose():
    """Test get_container_info returns None when docker_compose reference is missing"""

    container = ComposeContainer()
    info = container.get_container_info()
    assert info is None


@pytest.fixture
def published_port() -> Iterator[int]:
    """Host port of a local HTTP server, standing in for the published port of a compose service."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield server.server_port
        server.shutdown()
        thread.join()


@pytest.mark.parametrize("strategy_class", [HttpWaitStrategy, PortWaitStrategy])
def test_compose_waiting_for_uses_published_port(
    strategy_class: type[Union[HttpWaitStrategy, PortWaitStrategy]], published_port: int, mocker: MockerFixture
) -> None:
    """waiting_for() takes the internal port, but has to connect to the port published on the host."""
    internal_port = 1  # nothing listens here on the host
    ps_output = {
        "Service": "web",
        "State": "running",
        "Publishers": [
            {"URL": "0.0.0.0", "TargetPort": internal_port, "PublishedPort": published_port, "Protocol": "tcp"},
            {"URL": "::", "TargetPort": internal_port, "PublishedPort": published_port, "Protocol": "tcp"},
        ],
    }
    mocker.patch.object(
        DockerCompose,
        "_run_command",
        return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps(ps_output).encode()),
    )
    strategy: WaitStrategy = strategy_class(internal_port).with_startup_timeout(1)

    DockerCompose(context=FIXTURES / "port_single").waiting_for({"web": strategy}).start()


def _publisher(url: Optional[str], target: int, published: int, protocol: str = "tcp") -> dict[str, Any]:
    return {"URL": url, "TargetPort": target, "PublishedPort": published, "Protocol": protocol}


@pytest.mark.parametrize(
    "publishers, expected",
    [
        pytest.param([_publisher("0.0.0.0", 80, 32768), _publisher("::", 80, 32768)], 32768, id="ipv4_and_ipv6"),
        pytest.param([_publisher("::", 80, 32769), _publisher("0.0.0.0", 80, 32768)], 32768, id="ipv4_first"),
        pytest.param([_publisher("::1", 80, 32769)], 32769, id="ipv6_only"),
        pytest.param([_publisher("0.0.0.0", 80, 5353, "udp"), _publisher("0.0.0.0", 80, 32768)], 32768, id="tcp_only"),
        pytest.param([_publisher("0.0.0.0", 443, 32768), _publisher("0.0.0.0", 80, 32769)], 32769, id="by_target"),
        pytest.param([_publisher("", 80, 32768)], 32768, id="podman_empty_url"),
        pytest.param([_publisher("", 80, 0)], 80, id="exposed_but_not_published"),
        pytest.param([], 80, id="host_network"),
        pytest.param(None, 80, id="null_publishers"),
    ],
)
def test_compose_container_get_exposed_port(publishers: Any, expected: int) -> None:
    assert ComposeContainer(Publishers=publishers).get_exposed_port(80) == expected


@pytest.mark.parametrize(
    "docker_host, publishers, expected",
    [
        pytest.param(None, [_publisher("0.0.0.0", 80, 1), _publisher("::", 80, 1)], "127.0.0.1", id="wildcard"),
        pytest.param(None, [_publisher("192.168.1.5", 80, 1)], "192.168.1.5", id="bound_address"),
        pytest.param(
            None,
            [_publisher("192.168.1.5", 80, 1), _publisher("127.0.0.1", 81, 2)],
            "127.0.0.1",
            id="several_addresses",
        ),
        pytest.param(None, [_publisher("", 80, 1)], "127.0.0.1", id="podman_empty_url"),
        pytest.param(None, [], "127.0.0.1", id="host_network"),
        pytest.param(None, None, "127.0.0.1", id="null_publishers"),
        pytest.param("ssh://user@10.0.0.5", [_publisher("0.0.0.0", 80, 1)], "10.0.0.5", id="ssh"),
        pytest.param("ssh://user@10.0.0.5", [], "10.0.0.5", id="ssh_host_network"),
    ],
)
def test_compose_container_get_container_host_ip(
    docker_host: Optional[str], publishers: Any, expected: str, mocker: MockerFixture
) -> None:
    mocker.patch("testcontainers.core.docker_client.get_docker_host", return_value=docker_host)
    assert ComposeContainer(Publishers=publishers).get_container_host_ip() == expected
