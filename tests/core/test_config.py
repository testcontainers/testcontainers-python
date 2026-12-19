import logging
import tempfile
from unittest.mock import Mock

import pytest

from testcontainers.core.config import (
    TC_FILE,
    TestcontainersConfiguration,
    get_docker_socket,
    get_user_overwritten_connection_mode,
)
from testcontainers.core.config import (
    TestcontainersConfiguration as TCC,
)


def test_read_tc_properties(monkeypatch: pytest.MonkeyPatch) -> None:
    with tempfile.TemporaryDirectory() as tmpdirname:
        file = f"{tmpdirname}/{TC_FILE}"
        with open(file, "w") as f:
            f.write("tc.host=some_value\n")

        monkeypatch.setattr("testcontainers.core.config.TC_GLOBAL", file)

        config = TCC()
        assert config.tc_properties == {"tc.host": "some_value"}


def test_read_tc_properties_java_escapes(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    The properties file is also written by Java tooling (e.g. Testcontainers Desktop),
    which escapes ``:`` and ``=`` with a backslash.
    """
    with tempfile.TemporaryDirectory() as tmpdirname:
        file = f"{tmpdirname}/{TC_FILE}"
        with open(file, "w") as f:
            f.write("#Modified by Testcontainers Desktop\n")
            f.write("# commented.out=value\n")
            f.write("tc.host=tcp\\://127.0.0.1\\:42319\n")
            f.write("some.key=a\\=b=c\n")

        monkeypatch.setattr("testcontainers.core.config.TC_GLOBAL", file)

        config = TCC()
        assert config.tc_properties == {"tc.host": "tcp://127.0.0.1:42319", "some.key": "a=b=c"}


def test_hub_image_name_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Ensure that the hub_image_name_prefix configuration variable can be read from the environment
    """
    monkeypatch.setenv("TESTCONTAINERS_HUB_IMAGE_NAME_PREFIX", "myregistry.local/")
    config = TCC()
    assert config.hub_image_name_prefix == "myregistry.local/"


def test_set_tc_properties(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Ensure the configuration file variables can be read if no environment variable is set
    """
    with tempfile.TemporaryDirectory() as tmpdirname:
        file = f"{tmpdirname}/{TC_FILE}"
        with open(file, "w") as f:
            f.write("ryuk.disabled=true\n")
            f.write("ryuk.container.privileged=false\n")

        monkeypatch.setattr("testcontainers.core.config.TC_GLOBAL", file)

        config = TCC()

        assert config.ryuk_disabled
        assert not config.ryuk_privileged


def test_override_tc_properties_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Ensure that we can re-set the configuration variables programattically to override
    testcontainers.properties
    """
    with tempfile.TemporaryDirectory() as tmpdirname:
        file = f"{tmpdirname}/{TC_FILE}"
        with open(file, "w") as f:
            f.write("ryuk.disabled=true\n")
            f.write("ryuk.container.privileged=false\n")

        monkeypatch.setattr("testcontainers.core.config.TC_GLOBAL", file)

        config = TCC()
        config.ryuk_disabled = False
        config.ryuk_privileged = True

        assert not config.ryuk_disabled
        assert config.ryuk_privileged


def test_override_tc_properties_2(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Ensure that we can override the testcontainers.properties with environment variables
    """
    with tempfile.TemporaryDirectory() as tmpdirname:
        file = f"{tmpdirname}/{TC_FILE}"
        with open(file, "w") as f:
            f.write("ryuk.disabled=true\n")
            f.write("ryuk.container.privileged=false\n")

        monkeypatch.setattr("testcontainers.core.config.TC_GLOBAL", file)

        import os

        os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "false"
        os.environ["TESTCONTAINERS_RYUK_PRIVILEGED"] = "true"

        config = TCC()

        assert config.ryuk_disabled is False
        assert config.ryuk_privileged is True


@pytest.mark.parametrize("docker_auth_config_env", ["key=value", ""])
@pytest.mark.parametrize("warning_dict", [{}, {"key": "value"}, {"DOCKER_AUTH_CONFIG": "TEST"}])
@pytest.mark.parametrize("warning_dict_post", [{}, {"key": "value"}, {"DOCKER_AUTH_CONFIG": "TEST"}])
def test_docker_auth_config(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    docker_auth_config_env: str,
    warning_dict: dict[str, str],
    warning_dict_post: dict[str, str],
) -> None:
    monkeypatch.setattr("testcontainers.core.config._WARNINGS", warning_dict)
    monkeypatch.setenv("DOCKER_AUTH_CONFIG", docker_auth_config_env)
    caplog.set_level(logging.WARNING)

    config = TCC()
    if not docker_auth_config_env:
        assert config.docker_auth_config == ""
        assert caplog.text == ""
    else:
        assert config.docker_auth_config == docker_auth_config_env

    if "DOCKER_AUTH_CONFIG" in warning_dict:
        assert warning_dict["DOCKER_AUTH_CONFIG"] in caplog.text

    if warning_dict == {}:
        monkeypatch.setattr("testcontainers.core.config._WARNINGS", warning_dict_post)

    config.docker_auth_config = "new_value"
    assert config.docker_auth_config == "new_value"


def test_tc_properties_get_tc_host() -> None:
    config = TCC()
    config.tc_properties = {"tc.host": "some_value"}
    assert config.tc_properties_get_tc_host() == "some_value"


def test_timeout() -> None:
    config = TCC()
    config.max_tries = 2
    config.sleep_time = 3
    assert config.timeout == 6


def test_invalid_connection_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TESTCONTAINERS_CONNECTION_MODE", "FOOBAR")
    with pytest.raises(ValueError, match=r"Error parsing TESTCONTAINERS_CONNECTION_MODE.*FOOBAR.*"):
        get_user_overwritten_connection_mode()


@pytest.mark.parametrize("mode, use_mapped", [("bridge_ip", False), ("gateway_ip", True), ("docker_host", True)])
def test_valid_connection_mode(monkeypatch: pytest.MonkeyPatch, mode: str, use_mapped: bool) -> None:
    monkeypatch.setenv("TESTCONTAINERS_CONNECTION_MODE", mode)
    uo_cmo = get_user_overwritten_connection_mode()
    assert uo_cmo
    assert uo_cmo.use_mapped_port is use_mapped
    cmo = TestcontainersConfiguration().connection_mode_override
    assert cmo
    assert cmo.use_mapped_port is use_mapped


def test_no_connection_mode_given(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TESTCONTAINERS_CONNECTION_MODE", raising=False)
    assert get_user_overwritten_connection_mode() is None


def test_get_docker_socket_uses_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    If TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE env var is given prefer it
    """
    monkeypatch.setenv("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", "/var/test.socket")
    assert get_docker_socket() == "/var/test.socket"


@pytest.fixture
def mock_docker_client_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Ensure the docker client does not make any actual network calls
    """
    from docker.api.client import APIClient
    from docker.transport.sshconn import SSHHTTPAdapter

    # ensure that no actual connection is tried
    monkeypatch.setattr(SSHHTTPAdapter, "_connect", Mock())
    monkeypatch.setattr(SSHHTTPAdapter, "_create_paramiko_client", Mock())
    monkeypatch.setattr(APIClient, "_retrieve_server_version", Mock(return_value="1.47"))


@pytest.mark.usefixtures("mock_docker_client_connections")
def test_get_docker_host_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    If non socket docker-host is given return default

    Still ryuk will properly still not work but this is the historical default

    """
    monkeypatch.delenv("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", raising=False)
    # Define Fake SSH Docker client
    monkeypatch.setenv("DOCKER_HOST", "ssh://remote_host")
    assert get_docker_socket() == "/var/run/docker.sock"


@pytest.mark.usefixtures("mock_docker_client_connections")
def test_get_docker_host_non_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Use the socket determined by the Docker API Adapter
    """
    monkeypatch.delenv("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", raising=False)
    # Define a Non-Root like Docker Client
    monkeypatch.setenv("DOCKER_HOST", "unix://var/run/user/1000/docker.sock")
    assert get_docker_socket() == "/var/run/user/1000/docker.sock"


@pytest.mark.usefixtures("mock_docker_client_connections")
def test_get_docker_host_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Use the socket determined by the Docker API Adapter
    """
    monkeypatch.delenv("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", raising=False)
    # Define a Root like Docker Client
    monkeypatch.setenv("DOCKER_HOST", "unix://")
    assert get_docker_socket() == "/var/run/docker.sock"


def test_deprecated_settings() -> None:
    """
    Getting deprecated settings raises a DepcrationWarning
    """
    from testcontainers.core import config

    with pytest.warns(DeprecationWarning):
        assert config.TIMEOUT


def test_attribut_error() -> None:
    """
    Accessing a not existing attribute raises an AttributeError
    """
    from testcontainers.core import config

    with pytest.raises(AttributeError):
        config.missing  # noqa: B018
