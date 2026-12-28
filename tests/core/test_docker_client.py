import json
import os
from collections import namedtuple
from typing import Any
from unittest import mock
from unittest.mock import MagicMock, patch

import docker
import pytest
from docker.models.networks import Network

from testcontainers.core import utils
from testcontainers.core.auth import parse_docker_auth_config
from testcontainers.core.config import ConnectionMode
from testcontainers.core.config import testcontainers_config as c
from testcontainers.core.container import DockerContainer
from testcontainers.core.docker_client import DockerClient, is_ssh_docker_host
from testcontainers.core.image import DockerImage


def _expected_from_env_kwargs(**kwargs: Any) -> dict[str, Any]:
    """Build the kwargs we expect ``docker.from_env`` to be called with.

    When DOCKER_HOST is SSH-based, ``use_ssh_client=True`` is added automatically.
    """
    if is_ssh_docker_host():
        kwargs.setdefault("use_ssh_client", True)
    return kwargs


@pytest.mark.parametrize(
    "host,expected",
    [
        ("::1", "32769"),
        ("127.0.0.1", "32768"),
        ("docker.example", "32768"),
        ("::2", "32770"),
    ],
)
def test_port_selects_binding_for_host_address_family(host: str, expected: str) -> None:
    with patch("testcontainers.core.docker_client.docker"):
        client = DockerClient()
        client.client.api.port.return_value = [
            {"HostIp": "0.0.0.0", "HostPort": "32768"},
            {"HostIp": "::", "HostPort": "32769"},
            {"HostIp": "::2", "HostPort": "32770"},
        ]
        with patch.object(client, "host", return_value=host):
            assert client.port("container", 5432) == expected


def test_docker_client_from_env():
    test_kwargs = {"test_kw": "test_value"}
    mock_docker = MagicMock(spec=docker)
    with patch("testcontainers.core.docker_client.docker", mock_docker):
        DockerClient(**test_kwargs)

    mock_docker.from_env.assert_called_with(**_expected_from_env_kwargs(**test_kwargs))


def test_docker_client_login_no_login():
    with patch.dict(os.environ, {}, clear=True):
        mock_docker = MagicMock(spec=docker)
        with patch("testcontainers.core.docker_client.docker", mock_docker):
            DockerClient()

        mock_docker.from_env.return_value.login.assert_not_called()


def test_docker_client_login():
    mock_docker = MagicMock(spec=docker)
    mock_parse_docker_auth_config = MagicMock(spec=parse_docker_auth_config)
    mock_utils = MagicMock()
    mock_utils.parse_docker_auth_config = mock_parse_docker_auth_config
    Auth = namedtuple("Auth", "value")
    mock_parse_docker_auth_config.return_value = [Auth("test")]

    with (
        mock.patch.object(c, "_docker_auth_config", "test"),
        patch("testcontainers.core.docker_client.docker", mock_docker),
        patch("testcontainers.core.docker_client.parse_docker_auth_config", mock_parse_docker_auth_config),
    ):
        DockerClient()

    mock_docker.from_env.return_value.login.assert_called_with(**{"value": "test"})


def test_docker_client_login_empty_get_docker_auth_config():
    mock_docker = MagicMock(spec=docker)
    mock_get_docker_auth_config = MagicMock()
    mock_get_docker_auth_config.return_value = None

    with (
        mock.patch.object(c, "_docker_auth_config", "test"),
        patch("testcontainers.core.docker_client.docker", mock_docker),
        patch("testcontainers.core.docker_client.get_docker_auth_config", mock_get_docker_auth_config),
    ):
        DockerClient()

    mock_docker.from_env.return_value.login.assert_not_called()


def test_docker_client_login_empty_parse_docker_auth_config():
    mock_docker = MagicMock(spec=docker)
    mock_parse_docker_auth_config = MagicMock(spec=parse_docker_auth_config)
    mock_utils = MagicMock()
    mock_utils.parse_docker_auth_config = mock_parse_docker_auth_config
    mock_parse_docker_auth_config.return_value = None

    with (
        mock.patch.object(c, "_docker_auth_config", "test"),
        patch("testcontainers.core.docker_client.docker", mock_docker),
        patch("testcontainers.core.docker_client.parse_docker_auth_config", mock_parse_docker_auth_config),
    ):
        DockerClient()

    mock_docker.from_env.return_value.login.assert_not_called()


# This is used to make sure we don't fail (nor try to login) when we have unsupported auth config
@pytest.mark.parametrize("auth_config_sample", [{"credHelpers": {"test": "login"}}, {"credsStore": "login"}])
def test_docker_client_login_unsupported_auth_config(auth_config_sample):
    mock_docker = MagicMock(spec=docker)
    mock_get_docker_auth_config = MagicMock()
    mock_get_docker_auth_config.return_value = json.dumps(auth_config_sample)

    with (
        mock.patch.object(c, "_docker_auth_config", "test"),
        patch("testcontainers.core.docker_client.docker", mock_docker),
        patch("testcontainers.core.docker_client.get_docker_auth_config", mock_get_docker_auth_config),
    ):
        DockerClient()

    mock_docker.from_env.return_value.login.assert_not_called()


def test_container_docker_client_kw():
    test_kwargs = {"test_kw": "test_value"}
    mock_docker = MagicMock(spec=docker)
    with patch("testcontainers.core.docker_client.docker", mock_docker):
        DockerContainer(image="", docker_client_kw=test_kwargs)

    mock_docker.from_env.assert_called_with(**_expected_from_env_kwargs(**test_kwargs))


def test_image_docker_client_kw():
    test_kwargs = {"test_kw": "test_value"}
    mock_docker = MagicMock(spec=docker)
    with patch("testcontainers.core.docker_client.docker", mock_docker):
        DockerImage(name="", path="", docker_client_kw=test_kwargs)

    mock_docker.from_env.assert_called_with(**_expected_from_env_kwargs(**test_kwargs))


def test_host_prefer_host_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(c, "tc_host_override", "my_docker_host")
    assert DockerClient().host() == "my_docker_host"


@pytest.mark.parametrize(
    "base_url, expected",
    [
        pytest.param("http://[-", "localhost", id="invalid_url"),
        pytest.param("http+docker://localhost", "localhost", id="docker_socket"),
        pytest.param("http://localnpipe", "localhost", id="docker_socket_windows"),
        pytest.param("http://some_host", "some_host", id="other_host"),
        pytest.param("unix://something", "1.2.3.4", id="inside_container_socket"),
    ],
)
def test_host(monkeypatch: pytest.MonkeyPatch, base_url: str, expected: str) -> None:
    if is_ssh_docker_host():
        pytest.skip("base_url parsing is not exercised under SSH (host() returns SSH hostname)")
    client = DockerClient()
    monkeypatch.setattr(client.client.api, "base_url", base_url)
    monkeypatch.setattr(c, "tc_host_override", None)
    # overwrite some utils in order to test all branches of host
    monkeypatch.setattr(utils, "is_windows", lambda: True)
    monkeypatch.setattr(utils, "inside_container", lambda: True)
    monkeypatch.setattr(utils, "default_gateway_ip", lambda: "1.2.3.4")

    assert client.host() == expected


def test_get_connection_mode_overwritten(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(c, "connection_mode_override", ConnectionMode.gateway_ip)
    assert DockerClient().get_connection_mode() == ConnectionMode.gateway_ip


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1"])
def test_get_connection_mode_localhost_inside_container(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    """
    If docker host is localhost and we are inside a container prefer gateway_ip
    """
    client = DockerClient()
    monkeypatch.setattr(c, "connection_mode_override", None)
    monkeypatch.setattr(client, "host", lambda: host)
    monkeypatch.setattr(client, "find_host_network", lambda: None)
    monkeypatch.setattr(utils, "inside_container", lambda: True)
    assert client.get_connection_mode() == ConnectionMode.gateway_ip


def test_get_connection_mode_remote_docker_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Use docker_host inside container if remote docker host is given
    """
    client = DockerClient()
    monkeypatch.setattr(c, "connection_mode_override", None)
    monkeypatch.setattr(client, "host", lambda: "remote.docker.host")
    monkeypatch.setattr(client, "find_host_network", lambda: None)
    monkeypatch.setattr(utils, "inside_container", lambda: True)
    assert client.get_connection_mode() == ConnectionMode.docker_host


def test_get_connection_mode_dood(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    For docker out of docker (docker socket mount), we expect to be able
    to find a host network.

    In this case we should use the bridge ip as we can't expect
    that either docker_host nor gateway_ip of the container are actually
    reachable from within this network.

    This is the case for instance if using Gitlab CIs `FF_NETWORK_PER_BUILD` flag
    """
    client = DockerClient()
    monkeypatch.setattr(c, "connection_mode_override", None)
    monkeypatch.setattr(client, "host", lambda: "localhost")
    monkeypatch.setattr(client, "find_host_network", lambda: "new_bridge_network")
    monkeypatch.setattr(utils, "inside_container", lambda: True)
    assert client.get_connection_mode() == ConnectionMode.bridge_ip


def test_find_host_network_invalid_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    If the hostname can't be resolved just return None
    """
    client = DockerClient()
    monkeypatch.setattr(client, "host", lambda: "this does not exists")
    assert client.find_host_network() is None


@pytest.mark.parametrize(
    "subnet, expected",
    [
        ("172.22.0.0/16", "runner-network"),
        ("172.22.0.7/25", "runner-network"),
        ("172.22.0.129/25", None),
    ],
    ids=["canonical", "host-bits", "outside-subnet"],
)
def test_find_host_network_found_by_docker_host(
    monkeypatch: pytest.MonkeyPatch, subnet: str, expected: str | None
) -> None:
    monkeypatch.setattr(docker, "from_env", MagicMock())
    client = DockerClient()
    monkeypatch.setattr(client, "host", lambda: "172.22.0.1")

    networks: list[dict[str, Any]] = [
        # a network without IPAM
        {"Name": "host"},
        # network with invalid subnet
        {
            "Name": "invalid",
            "IPAM": {"Config": [{"Gateway": "172.22.0.1", "Subnet": "invalid subnet"}]},
        },
        {
            "Attachable": False,
            "ConfigFrom": {"Network": ""},
            "ConfigOnly": False,
            "Containers": {},
            "Created": "2024-10-11T16:08:36.005642863Z",
            "Driver": "bridge",
            "EnableIPv6": False,
            "Name": "runner-network",
            "IPAM": {
                "Config": [{"Gateway": "172.22.0.1", "Subnet": subnet}],
                "Driver": "default",
                "Options": None,
            },
        },
    ]

    class FakeNetworks:
        def list(self, filters: dict[str, str]) -> list[Network]:
            assert filters == {"type": "custom"}
            return [Network(network) for network in networks]

    class FakeClient:
        @property
        def networks(self):
            return FakeNetworks()

    monkeypatch.setattr(client, "client", FakeClient())

    assert client.find_host_network() == expected


def test_find_host_network_found_by_running_id(monkeypatch: pytest.MonkeyPatch) -> None:
    client = DockerClient()
    fake_id = "abcde1234"

    def network_name(container_id: str) -> str:
        assert container_id == fake_id
        return "FAKE_NETWORK"

    monkeypatch.setattr(utils, "get_running_in_container_id", lambda: fake_id)
    monkeypatch.setattr(client, "network_name", network_name)

    assert client.find_host_network() == "FAKE_NETWORK"


@pytest.mark.parametrize(
    "docker_host",
    [
        pytest.param(None, id="default_host"),
        pytest.param("unix:///tmp/docker.sock", id="explicit_host"),
    ],
)
def test_run_uses_found_network(monkeypatch: pytest.MonkeyPatch, docker_host: str | None) -> None:
    get_host = MagicMock(return_value=None)
    monkeypatch.setattr("testcontainers.core.docker_client.get_docker_host", get_host)
    monkeypatch.setattr("testcontainers.core.docker_client.get_docker_auth_config", lambda: None)
    mock_client = MagicMock()
    mock_client.containers.run.return_value = b"CONTAINER"
    monkeypatch.setattr("testcontainers.core.docker_client.docker.from_env", lambda **kwargs: mock_client)
    client = DockerClient()
    get_host.return_value = docker_host
    find_host_network = MagicMock(return_value="new_bridge_network")
    monkeypatch.setattr(client, "find_host_network", find_host_network)

    assert client.run("test") == b"CONTAINER"

    mock_client.containers.run.assert_called_once()
    run_kwargs = mock_client.containers.run.call_args.kwargs
    if docker_host is None:
        find_host_network.assert_called_once_with()
        assert run_kwargs["network"] == "new_bridge_network"
    else:
        find_host_network.assert_not_called()
        assert "network" not in run_kwargs


@pytest.mark.parametrize(
    "docker_host, expected",
    [
        pytest.param("ssh://user@192.168.1.42", "ssh://user@192.168.1.42", id="no_path"),
        pytest.param("ssh://user@host/", "ssh://user@host", id="trailing_slash"),
        pytest.param("ssh://user@host/some/path", "ssh://user@host", id="strips_path"),
        pytest.param("tcp://localhost:2375", "tcp://localhost:2375", id="tcp_unchanged"),
        pytest.param("unix:///var/run/docker.sock", "unix:///var/run/docker.sock", id="unix_unchanged"),
    ],
)
def test_sanitize_docker_host(docker_host: str, expected: str) -> None:
    from testcontainers.core.docker_client import _sanitize_docker_host

    assert _sanitize_docker_host(docker_host) == expected


@pytest.mark.parametrize(
    "docker_host, expected_hostname",
    [
        pytest.param("ssh://user@192.168.1.42", "192.168.1.42", id="ssh_ip"),
        pytest.param("ssh://user@myhost.example.com", "myhost.example.com", id="ssh_fqdn"),
        pytest.param("tcp://localhost:2375", None, id="tcp_returns_none"),
        pytest.param(None, None, id="unset_returns_none"),
    ],
)
def test_get_docker_host_hostname(monkeypatch: pytest.MonkeyPatch, docker_host: str, expected_hostname) -> None:
    from testcontainers.core.docker_client import get_docker_host_hostname

    monkeypatch.setattr(c, "tc_properties_get_tc_host", lambda: None)
    monkeypatch.setattr("testcontainers.core.docker_client._get_docker_host_from_context", lambda: None)
    if docker_host:
        monkeypatch.setenv("DOCKER_HOST", docker_host)
    else:
        monkeypatch.delenv("DOCKER_HOST", raising=False)
    assert get_docker_host_hostname() == expected_hostname


def test_ssh_docker_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify SSH DOCKER_HOST sets use_ssh_client and host() returns the remote hostname."""
    monkeypatch.setenv("DOCKER_HOST", "ssh://user@10.0.0.1")
    monkeypatch.setattr(c, "tc_properties_get_tc_host", lambda: None)
    monkeypatch.setattr(c, "tc_host_override", None)
    mock_docker = MagicMock(spec=docker)
    with patch("testcontainers.core.docker_client.docker", mock_docker):
        client = DockerClient()
    mock_docker.from_env.assert_called_once_with(use_ssh_client=True)
    assert client.host() == "10.0.0.1"


_PODMAN_DAEMON_ERROR = RuntimeError("daemon unreachable")


@pytest.mark.parametrize(
    "version, expected",
    [
        pytest.param({"Platform": {"Name": "Docker Engine - Community"}}, False, id="docker_platform"),
        pytest.param({"Platform": {"Name": "Podman Engine"}}, True, id="podman_platform"),
        pytest.param({"Platform": {}, "Components": [{"Name": "podman"}]}, True, id="podman_components_fallback"),
        pytest.param({}, False, id="empty_version_no_match"),
        pytest.param(_PODMAN_DAEMON_ERROR, False, id="daemon_error_swallowed"),
    ],
)
def test_is_podman(monkeypatch: pytest.MonkeyPatch, version: object, expected: bool) -> None:
    from testcontainers.core import docker_client as dc

    dc.is_podman.cache_clear()
    # Force the no-host branch so the test is deterministic regardless of the
    # docker context configured on the machine running it.
    monkeypatch.setattr("testcontainers.core.docker_client.get_docker_host", lambda: None)
    mock_client = MagicMock()
    if isinstance(version, Exception):
        monkeypatch.setattr("testcontainers.core.docker_client.docker.from_env", MagicMock(side_effect=version))
    else:
        mock_client.version.return_value = version
        monkeypatch.setattr("testcontainers.core.docker_client.docker.from_env", lambda: mock_client)
    try:
        # Call twice to also assert the lru_cache only hits the daemon once.
        assert dc.is_podman() is expected
        assert dc.is_podman() is expected
        if not isinstance(version, Exception):
            assert mock_client.version.call_count == 1
    finally:
        dc.is_podman.cache_clear()


def test_is_podman_uses_resolved_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """When a host is resolved (e.g. from the docker context), is_podman must
    query that host rather than falling back to docker.from_env defaults."""
    from testcontainers.core import docker_client as dc

    dc.is_podman.cache_clear()
    monkeypatch.setattr("testcontainers.core.docker_client.get_docker_host", lambda: "ssh://root@remote-podman")
    mock_client = MagicMock()
    mock_client.version.return_value = {"Platform": {"Name": "Podman Engine"}}
    mock_docker_client = MagicMock(return_value=mock_client)
    monkeypatch.setattr("testcontainers.core.docker_client.docker.DockerClient", mock_docker_client)
    monkeypatch.setattr(
        "testcontainers.core.docker_client.docker.from_env",
        MagicMock(side_effect=AssertionError("should not call from_env when host resolved")),
    )
    try:
        assert dc.is_podman() is True
        mock_docker_client.assert_called_once_with(base_url="ssh://root@remote-podman", use_ssh_client=True)
    finally:
        dc.is_podman.cache_clear()


def _mock_docker_context(name: str, host: str) -> MagicMock:
    context = MagicMock()
    context.Name = name
    context.Host = host
    return context


@pytest.mark.parametrize(
    "context, expected",
    [
        pytest.param(_mock_docker_context("remote", "ssh://user@10.0.0.1"), "ssh://user@10.0.0.1", id="returns_host"),
        pytest.param(
            _mock_docker_context("default", "unix:///var/run/docker.sock"), None, id="default_context_skipped"
        ),
        pytest.param(_mock_docker_context("remote", ""), None, id="empty_host_returns_none"),
        pytest.param(None, None, id="no_current_context"),
    ],
)
def test_get_docker_host_from_context(monkeypatch: pytest.MonkeyPatch, context, expected) -> None:
    from testcontainers.core.docker_client import _get_docker_host_from_context

    monkeypatch.setattr(
        "testcontainers.core.docker_client.ContextAPI.get_current_context",
        lambda: context,
    )
    assert _get_docker_host_from_context() == expected


def test_get_docker_host_from_context_swallows_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """A malformed docker config should not crash; we fall through to None."""
    from testcontainers.core.docker_client import _get_docker_host_from_context

    def _raise() -> None:
        raise RuntimeError("broken docker config")

    monkeypatch.setattr("testcontainers.core.docker_client.ContextAPI.get_current_context", _raise)
    assert _get_docker_host_from_context() is None


def test_get_docker_host_falls_back_to_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """When tc.host and DOCKER_HOST are unset, the current docker context wins."""
    from testcontainers.core.docker_client import get_docker_host

    monkeypatch.setattr(c, "tc_properties_get_tc_host", lambda: None)
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setattr(
        "testcontainers.core.docker_client.ContextAPI.get_current_context",
        lambda: _mock_docker_context("remote", "ssh://user@10.0.0.1"),
    )
    assert get_docker_host() == "ssh://user@10.0.0.1"
