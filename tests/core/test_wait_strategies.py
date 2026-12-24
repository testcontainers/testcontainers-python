import io
import itertools
import logging
import re
import socket
import time
from datetime import timedelta
from email.message import Message
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import pytest

from testcontainers.core.wait_strategies import (
    CompositeWaitStrategy,
    FileExistsWaitStrategy,
    HealthcheckWaitStrategy,
    HttpWaitStrategy,
    LogMessageWaitStrategy,
    PortWaitStrategy,
    WaitStrategy,
    WaitStrategyTarget,
)


class ConcreteWaitStrategy(WaitStrategy):
    """Concrete implementation for testing abstract base class."""

    def wait_until_ready(self, container: "WaitStrategyTarget") -> None:
        # Simple implementation that just waits a bit
        time.sleep(0.1)


class TestWaitStrategy:
    """Test the base WaitStrategy class."""

    def test_wait_strategy_initialization(self):
        strategy = ConcreteWaitStrategy()
        assert strategy._startup_timeout > 0
        assert strategy._poll_interval > 0

    @pytest.mark.parametrize(
        "timeout_value,expected_seconds",
        [
            (30, 30),
            (timedelta(seconds=45), 45),
            (60, 60),
            (timedelta(minutes=2), 120),
        ],
        ids=[
            "timeout_int_30_seconds",
            "timeout_timedelta_45_seconds",
            "timeout_int_60_seconds",
            "timeout_timedelta_2_minutes",
        ],
    )
    def test_with_startup_timeout(self, timeout_value, expected_seconds):
        strategy = ConcreteWaitStrategy()
        result = strategy.with_startup_timeout(timeout_value)
        assert result is strategy
        assert strategy._startup_timeout == expected_seconds

    @pytest.mark.parametrize(
        "interval_value,expected_seconds",
        [
            (2.5, 2.5),
            (timedelta(seconds=3), 3.0),
            (0.1, 0.1),
            (timedelta(milliseconds=500), 0.5),
        ],
        ids=[
            "interval_float_2_5_seconds",
            "interval_timedelta_3_seconds",
            "interval_float_0_1_seconds",
            "interval_timedelta_500_milliseconds",
        ],
    )
    def test_with_poll_interval(self, interval_value, expected_seconds):
        strategy = ConcreteWaitStrategy()
        result = strategy.with_poll_interval(interval_value)
        assert result is strategy
        assert strategy._poll_interval == expected_seconds

    def test_abstract_method(self):
        # Test that abstract base class cannot be instantiated
        with pytest.raises(TypeError, match="Can't instantiate abstract class"):
            WaitStrategy()  # type: ignore[abstract]


class TestLogMessageWaitStrategy:
    """Test the LogMessageWaitStrategy class."""

    @pytest.mark.parametrize(
        "message,times,predicate_streams_and",
        [
            ("test message", 1, False),
            (re.compile(r"test\d+"), 1, False),
            ("test", 3, False),
            ("test", 1, True),
            ("ready", 2, True),
        ],
        ids=[
            "simple_string_message",
            "regex_pattern_message",
            "message_with_times_3",
            "message_with_predicate_streams_and_true",
            "ready_message_with_times_and_predicate",
        ],
    )
    def test_log_message_wait_strategy_initialization(self, message, times, predicate_streams_and):
        strategy = LogMessageWaitStrategy(message, times=times, predicate_streams_and=predicate_streams_and)

        if isinstance(message, str):
            assert strategy._message.pattern == message
        else:
            assert strategy._message is message

        assert strategy._times == times
        assert strategy._predicate_streams_and is predicate_streams_and

    @pytest.mark.parametrize(
        "container_logs,expected_message,times,should_succeed",
        [
            ((b"test message", b""), "test message", 1, True),
            ((b"", b"test message"), "test message", 1, True),
            ((b"no match", b""), "test message", 1, False),
            ((b"test123", b""), re.compile(r"test\d+"), 1, True),
            ((b"test", b""), re.compile(r"test\d+"), 1, False),
            ((b"test", b""), re.compile(r"test"), 2, False),
            ((b"test test", b""), re.compile(r"test"), 2, True),
        ],
        ids=[
            "stdout_contains_message_success",
            "stderr_contains_message_success",
            "no_message_match_failure",
            "regex_pattern_match_success",
            "regex_pattern_no_match_failure",
            "message_found_once_but_required_twice_failure",
            "message_found_twice_as_required_success",
        ],
    )
    @patch("time.time")
    @patch("time.sleep")
    def test_wait_until_ready(self, mock_sleep, mock_time, container_logs, expected_message, times, should_succeed):
        strategy = LogMessageWaitStrategy(expected_message, times=times)
        mock_container = Mock()
        mock_container.get_logs.return_value = container_logs
        # Mock the wrapped container to simulate a running container
        mock_wrapped = Mock()
        mock_wrapped.status = "running"
        mock_wrapped.reload.return_value = None
        mock_container.get_wrapped_container.return_value = mock_wrapped
        # Configure time mock to simulate timeout for failure cases
        if should_succeed:
            mock_time.side_effect = [0, 1]
        else:
            mock_time.side_effect = itertools.count(start=0, step=1)
        if should_succeed:
            strategy.wait_until_ready(mock_container)
            mock_container.get_logs.assert_called_once()
        else:
            with pytest.raises(TimeoutError):
                strategy.wait_until_ready(mock_container)

    @patch("time.sleep")
    def test_wait_until_ready_includes_logs_when_container_exits(self, mock_sleep):
        strategy = LogMessageWaitStrategy("waiting for connections")
        mock_container = Mock()
        mock_container.get_logs.return_value = (
            b"Fatal: unknown option",
            b"stderr diagnostic line",
        )
        mock_wrapped = Mock()
        mock_wrapped.status = "exited"
        mock_wrapped.reload.return_value = None
        mock_container.get_wrapped_container.return_value = mock_wrapped

        with patch(
            "testcontainers.core.waiting_utils._get_container_status_info",
            return_value={"status": "exited", "exit_code": "1", "error": "", "health_status": "none"},
        ):
            with pytest.raises(RuntimeError, match="Recent stdout: .*Fatal: unknown option") as exc_info:
                strategy.wait_until_ready(mock_container)

        error_message = str(exc_info.value)
        assert "Recent stderr: stderr diagnostic line" in error_message
        assert "exit code: 1" in error_message


class TestHttpWaitStrategy:
    """Test the HttpWaitStrategy class."""

    @pytest.mark.parametrize("host", ["::1", "2001:db8::1", "[::1]", "127.0.0.1", "localhost"])
    @pytest.mark.parametrize("tls", [False, True])
    def test_http_wait_url_preserves_host_and_port(self, host, tls):
        from urllib.parse import urlsplit

        container = Mock()
        container.get_container_host_ip.return_value = host
        container.get_exposed_port.return_value = "49152"
        strategy = HttpWaitStrategy(8080, "/health?ready=1")
        if tls:
            strategy.using_tls()

        url = urlsplit(strategy._build_url(container))

        assert url.hostname == host.strip("[]")
        assert url.port == 49152
        assert url.scheme == ("https" if tls else "http")
        assert (url.path, url.query) == ("/health", "ready=1")

    @pytest.mark.parametrize(
        "port,path,expected_port,expected_path",
        [
            (8080, "/health", 8080, "/health"),
            (80, None, 80, "/"),
            (443, "/api/status", 443, "/api/status"),
            (3000, "", 3000, "/"),
        ],
        ids=[
            "port_8080_health_path",
            "port_80_default_path",
            "port_443_api_status_path",
            "port_3000_empty_path",
        ],
    )
    def test_http_wait_strategy_initialization(self, port, path, expected_port, expected_path):
        strategy = HttpWaitStrategy(port, path)
        assert strategy._port == expected_port
        assert strategy._path == expected_path
        assert strategy._status_codes == {200}
        assert strategy._method == "GET"

    @pytest.mark.parametrize(
        "status_codes",
        [
            [404],
            [200, 201],
            [500, 502, 503],
            [200, 404, 500],
        ],
        ids=[
            "single_status_code_404",
            "multiple_status_codes_200_201",
            "error_status_codes_500_502_503",
            "mixed_status_codes_200_404_500",
        ],
    )
    def test_for_status_code(self, status_codes):
        strategy = HttpWaitStrategy(8080)

        for code in status_codes:
            result = strategy.for_status_code(code)
            assert result is strategy
            assert code in strategy._status_codes

        # Default 200 should still be there
        assert 200 in strategy._status_codes

    @pytest.mark.parametrize(
        "predicate_description,status_code_predicate,response_predicate",
        [
            ("status_code_range", lambda code: 200 <= code < 300, None),
            ("status_code_equals_200", lambda code: code == 200, None),
            ("response_contains_ready", None, lambda body: "ready" in body),
            ("response_json_valid", None, lambda body: "status" in body),
            ("both_predicates", lambda code: code >= 200, lambda body: len(body) > 0),
        ],
        ids=[
            "status_code_range_200_to_300",
            "status_code_equals_200",
            "response_contains_ready",
            "response_json_valid",
            "both_status_and_response_predicates",
        ],
    )
    def test_predicates(self, predicate_description, status_code_predicate, response_predicate):
        strategy = HttpWaitStrategy(8080)

        if status_code_predicate:
            result = strategy.for_status_code_matching(status_code_predicate)
            assert result is strategy
            assert strategy._status_code_predicate is status_code_predicate

        if response_predicate:
            result = strategy.for_response_predicate(response_predicate)
            assert result is strategy
            assert strategy._response_predicate is response_predicate

    @pytest.mark.parametrize(
        "tls_config,expected_tls,expected_insecure",
        [
            ({"insecure": True}, True, True),
            ({"insecure": False}, True, False),
            ({}, True, False),
        ],
        ids=[
            "tls_insecure_true",
            "tls_insecure_false",
            "tls_default_insecure_false",
        ],
    )
    def test_using_tls(self, tls_config, expected_tls, expected_insecure):
        strategy = HttpWaitStrategy(8080)
        result = strategy.using_tls(**tls_config)
        assert result is strategy
        assert strategy._tls is expected_tls
        assert strategy._insecure_tls is expected_insecure

    @pytest.mark.parametrize(
        "headers",
        [
            {"Authorization": "Bearer token"},
            {"Content-Type": "application/json"},
            {"User-Agent": "test", "Accept": "text/html"},
        ],
        ids=[
            "single_header_authorization",
            "single_header_content_type",
            "multiple_headers_user_agent_accept",
        ],
    )
    def test_with_header(self, headers):
        strategy = HttpWaitStrategy(8080)

        for key, value in headers.items():
            result = strategy.with_header(key, value)
            assert result is strategy
            assert strategy._headers[key] == value

    @pytest.mark.parametrize(
        "credentials",
        [
            ("user", "pass"),
            ("admin", "secret123"),
            ("test", ""),
        ],
        ids=[
            "basic_credentials_user_pass",
            "basic_credentials_admin_secret",
            "basic_credentials_test_empty",
        ],
    )
    def test_with_basic_credentials(self, credentials):
        strategy = HttpWaitStrategy(8080)
        result = strategy.with_basic_credentials(*credentials)
        assert result is strategy
        assert strategy._basic_auth == credentials

    @pytest.mark.parametrize(
        "method",
        [
            "GET",
            "POST",
            "PUT",
            "DELETE",
            "HEAD",
        ],
        ids=[
            "method_get",
            "method_post",
            "method_put",
            "method_delete",
            "method_head",
        ],
    )
    def test_with_method(self, method):
        strategy = HttpWaitStrategy(8080)
        result = strategy.with_method(method)
        assert result is strategy
        assert strategy._method == method

    @pytest.mark.parametrize(
        "body",
        [
            '{"key": "value"}',
            '{"status": "ready"}',
            "data=test&format=json",
            "",
        ],
        ids=[
            "json_body_key_value",
            "json_body_status_ready",
            "form_data_body",
            "empty_body",
        ],
    )
    def test_with_body(self, body):
        strategy = HttpWaitStrategy(8080)
        result = strategy.with_body(body)
        assert result is strategy
        assert strategy._body == body

    @pytest.mark.parametrize(
        "url,expected_port,expected_path,expected_tls",
        [
            ("https://localhost:8080/api/health", 8080, "/api/health", True),
            ("http://localhost:3000", 3000, "/", False),
            ("https://example.com", 443, "/", True),
            ("http://localhost:80/", 80, "/", False),
        ],
        ids=[
            "https_localhost_8080_api_health",
            "http_localhost_3000_default_path",
            "https_example_com_default_port",
            "http_localhost_80_root_path",
        ],
    )
    def test_from_url(self, url, expected_port, expected_path, expected_tls):
        strategy = HttpWaitStrategy.from_url(url)
        assert strategy._port == expected_port
        assert strategy._path == expected_path
        assert strategy._tls is expected_tls

    @pytest.mark.parametrize(
        "url,expected_path",
        [
            ("http://localhost:8080/health?ready=true", "/health?ready=true"),
            ("http://localhost:8080?ready=true", "/?ready=true"),
            ("https://localhost/health?a=1&a=2&empty=", "/health?a=1&a=2&empty="),
            ("http://localhost/health?value=a%23b%26c#ignored", "/health?value=a%23b%26c"),
            ("http://localhost/health;version=2?ready=true", "/health;version=2?ready=true"),
        ],
    )
    def test_from_url_preserves_request_target(self, url, expected_path):
        strategy = HttpWaitStrategy.from_url(url)
        assert strategy._path == expected_path

    @pytest.mark.parametrize(
        "status_codes,expected_result",
        [
            ({503}, True),
            (set(), False),
        ],
        ids=[
            "accepted_error_status_code",
            "unaccepted_error_status_code",
        ],
    )
    @patch("testcontainers.core.wait_strategies.urlopen")
    def test_try_http_request_closes_http_error(self, mock_urlopen, status_codes, expected_result):
        """HTTPError holds the response's file object and must be closed (issue #1115)."""
        fp = io.BytesIO(b"error body")
        mock_urlopen.side_effect = HTTPError("http://localhost:8080/", 503, "Service Unavailable", Message(), fp)
        strategy = HttpWaitStrategy(8080)
        for code in status_codes:
            strategy.for_status_code(code)

        result = strategy._try_http_request("http://localhost:8080/", {}, None)

        assert result is expected_result
        assert fp.closed

    @pytest.mark.parametrize("status_code", [404, 503])
    @pytest.mark.parametrize("match_status_with_predicate", [False, True])
    @pytest.mark.parametrize("body,expected_result", [(b"starting", False), (b"ready", True)])
    @patch("testcontainers.core.wait_strategies.urlopen")
    def test_accepted_http_error_checks_response_body(
        self, mock_urlopen, status_code, match_status_with_predicate, body, expected_result
    ):
        fp = io.BytesIO(body)
        mock_urlopen.side_effect = HTTPError("http://localhost:8080/", status_code, "", Message(), fp)
        response_predicate = Mock(side_effect=lambda text: text == "ready")
        strategy = HttpWaitStrategy(8080).for_response_predicate(response_predicate)
        if match_status_with_predicate:
            strategy.for_status_code_matching(lambda code: code == status_code)
        else:
            strategy.for_status_code(status_code)

        result = strategy._try_http_request("http://localhost:8080/", {}, None)

        assert result is expected_result
        response_predicate.assert_called_once_with(body.decode())
        assert fp.closed

    @patch("testcontainers.core.wait_strategies.urlopen")
    def test_unaccepted_http_error_does_not_check_response_body(self, mock_urlopen):
        fp = io.BytesIO(b"ready")
        mock_urlopen.side_effect = HTTPError("http://localhost:8080/", 503, "", Message(), fp)
        response_predicate = Mock(return_value=True)
        strategy = HttpWaitStrategy(8080).for_response_predicate(response_predicate)

        assert not strategy._try_http_request("http://localhost:8080/", {}, None)

        response_predicate.assert_not_called()
        assert fp.closed

    @patch("testcontainers.core.wait_strategies.urlopen")
    def test_http_error_is_closed_when_response_predicate_raises(self, mock_urlopen):
        fp = io.BytesIO(b"invalid response")
        mock_urlopen.side_effect = HTTPError("http://localhost:8080/", 503, "", Message(), fp)
        response_predicate = Mock(side_effect=ValueError("invalid response"))
        strategy = HttpWaitStrategy(8080).for_status_code(503).for_response_predicate(response_predicate)

        with pytest.raises(ValueError, match="invalid response"):
            strategy._try_http_request("http://localhost:8080/", {}, None)

        assert fp.closed

    @patch("testcontainers.core.wait_strategies.time.sleep")
    @patch("testcontainers.core.wait_strategies.urlopen")
    def test_http_wait_retries_until_error_response_body_matches(self, mock_urlopen, mock_sleep):
        bodies = [io.BytesIO(b"starting"), io.BytesIO(b"ready")]
        mock_urlopen.side_effect = [HTTPError("http://localhost:8080/", 503, "", Message(), fp) for fp in bodies]
        container = Mock()
        container.get_container_host_ip.return_value = "localhost"
        container.get_exposed_port.return_value = 8080
        strategy = HttpWaitStrategy(8080).for_status_code(503).for_response_predicate(lambda body: body == "ready")

        strategy.wait_until_ready(container)

        assert mock_urlopen.call_count == 2
        mock_sleep.assert_called_once()
        assert all(fp.closed for fp in bodies)

    @patch("testcontainers.core.wait_strategies.time.sleep")
    @patch("testcontainers.core.wait_strategies.time.time", side_effect=[0, 0, 2])
    @patch("testcontainers.core.wait_strategies.urlopen")
    def test_http_wait_times_out_when_error_response_body_never_matches(self, mock_urlopen, mock_time, mock_sleep):
        fp = io.BytesIO(b"starting")
        mock_urlopen.side_effect = HTTPError("http://localhost:8080/", 503, "", Message(), fp)
        container = Mock()
        container.get_container_host_ip.return_value = "localhost"
        container.get_exposed_port.return_value = 8080
        strategy = (
            HttpWaitStrategy(8080)
            .for_status_code(503)
            .for_response_predicate(lambda body: body == "ready")
            .with_startup_timeout(1)
        )

        with pytest.raises(TimeoutError, match="HTTP endpoint not ready"):
            strategy.wait_until_ready(container)

        assert fp.closed


class TestHealthcheckWaitStrategy:
    """Test the HealthcheckWaitStrategy class."""

    def test_healthcheck_wait_strategy_initialization(self):
        strategy = HealthcheckWaitStrategy()
        # Should inherit from WaitStrategy
        assert hasattr(strategy, "_startup_timeout")
        assert hasattr(strategy, "_poll_interval")

    @pytest.mark.parametrize(
        "health_status,health_log,should_succeed,expected_error",
        [
            ("healthy", None, True, None),
            (
                "unhealthy",
                [{"ExitCode": 1, "Output": "Health check failed"}],
                False,
                "Container health check reported unhealthy",
            ),
            ("starting", None, False, "Container health check did not report healthy within 120.* seconds"),
            (None, None, False, "No health check configured"),
        ],
        ids=[
            "healthy_status_success",
            "unhealthy_status_failure",
            "starting_status_failure",
            "no_healthcheck_failure",
        ],
    )
    @patch("time.time")
    @patch("time.sleep")
    def test_wait_until_ready(self, mock_sleep, mock_time, health_status, health_log, should_succeed, expected_error):
        strategy = HealthcheckWaitStrategy()
        mock_container = Mock()

        # Mock the wrapped container
        mock_wrapped = Mock()
        mock_wrapped.status = "running"
        mock_wrapped.reload.return_value = None

        # Mock health check data
        health_data = {}
        if health_status:
            health_data = {"Status": health_status}
            if health_log:
                health_data["Log"] = health_log

        mock_wrapped.attrs = {"State": {"Health": health_data}}

        mock_container.get_wrapped_container.return_value = mock_wrapped

        # Configure time mock based on expected behavior
        if should_succeed:
            mock_time.side_effect = [0, 1]
        else:
            # For failure cases, we need more time values to handle the loop
            mock_time.side_effect = itertools.count(start=0, step=1)  # Provide enough values for the loop

        if should_succeed:
            strategy.wait_until_ready(mock_container)
        else:
            with pytest.raises((RuntimeError, TimeoutError), match=expected_error):
                strategy.wait_until_ready(mock_container)


class TestPortWaitStrategy:
    """Test the PortWaitStrategy class."""

    @pytest.mark.parametrize(
        "port",
        [
            8080,
            80,
            443,
            22,
            3306,
        ],
        ids=[
            "port_8080",
            "port_80",
            "port_443",
            "port_22",
            "port_3306",
        ],
    )
    def test_port_wait_strategy_initialization(self, port):
        strategy = PortWaitStrategy(port)
        assert strategy._port == port

    @pytest.mark.skipif(not socket.has_ipv6, reason="IPv6 is unavailable")
    def test_ipv6_loopback(self):
        try:
            server = socket.create_server(("::1", 0), family=socket.AF_INET6)
        except OSError as exc:
            pytest.skip(f"IPv6 loopback is unavailable: {exc}")

        with server:
            container = Mock()
            container.get_container_host_ip.return_value = "::1"
            container.get_exposed_port.return_value = server.getsockname()[1]
            PortWaitStrategy(8080).with_startup_timeout(1).with_poll_interval(0.01).wait_until_ready(container)

    @pytest.mark.parametrize(
        "connection_success,expected_behavior",
        [
            (True, "success"),
            (False, "timeout"),
        ],
        ids=[
            "socket_connection_success",
            "socket_connection_timeout",
        ],
    )
    @patch("socket.create_connection")
    @patch("time.time")
    @patch("time.sleep")
    def test_wait_until_ready(self, mock_sleep, mock_time, mock_socket, connection_success, expected_behavior):
        strategy = PortWaitStrategy(8080).with_startup_timeout(1)
        mock_container = Mock()
        mock_container.get_container_host_ip.return_value = "localhost"
        mock_container.get_exposed_port.return_value = 8080

        if connection_success:
            mock_time.side_effect = [0, 1]
        else:
            mock_socket.side_effect = ConnectionRefusedError()
            mock_time.side_effect = [0, 1, 2]

        if expected_behavior == "success":
            strategy.wait_until_ready(mock_container)
            mock_socket.return_value.__exit__.assert_called_once_with(None, None, None)
        else:
            with pytest.raises(TimeoutError, match=r"Port 8080 not available within 1.0 seconds"):
                strategy.wait_until_ready(mock_container)
            mock_sleep.assert_called_once_with(strategy._poll_interval)
        mock_socket.assert_called_once_with(("localhost", 8080), timeout=1)


class TestFileExistsWaitStrategy:
    """Test the FileExistsWaitStrategy class."""

    @pytest.mark.parametrize(
        "file_path",
        [
            "/tmp/test.txt",
            "/var/log/app.log",
            "/opt/app/config.yaml",
            "relative/path/file.conf",
        ],
        ids=[
            "tmp_file_path",
            "var_log_file_path",
            "opt_config_file_path",
            "relative_file_path",
        ],
    )
    def test_file_exists_wait_strategy_initialization(self, file_path):
        strategy = FileExistsWaitStrategy(file_path)
        # _file_path is stored as a Path object
        assert str(strategy._file_path) == file_path
        # Should inherit from WaitStrategy
        assert hasattr(strategy, "_startup_timeout")
        assert hasattr(strategy, "_poll_interval")

    @pytest.mark.parametrize(
        "file_exists,expected_behavior",
        [
            (True, "success"),
            (False, "timeout"),
        ],
        ids=[
            "file_exists_success",
            "file_not_exists_timeout",
        ],
    )
    @patch("pathlib.Path.is_file")
    @patch("time.time")
    @patch("time.sleep")
    def test_wait_until_ready(self, mock_sleep, mock_time, mock_is_file, file_exists, expected_behavior, caplog):
        strategy = FileExistsWaitStrategy("/tmp/test.txt").with_startup_timeout(1)
        mock_container = Mock()

        # Configure mocks based on expected behavior
        if file_exists:
            mock_is_file.return_value = True
            # Need multiple time values for debug logging
            mock_time.side_effect = [0, 0.1, 0.2]  # Start time, check time, logging time
        else:
            mock_is_file.return_value = False
            # Need more time values for the loop and logging calls
            mock_time.side_effect = itertools.count(start=0, step=0.6)  # Exceed timeout after a few iterations

        if expected_behavior == "success":
            strategy.wait_until_ready(mock_container)
            mock_is_file.assert_called()
        else:
            with pytest.raises(TimeoutError, match=r"File.*did not exist within.*seconds"):
                with caplog.at_level(logging.CRITICAL, logger="testcontainers.core.wait_strategies"):
                    strategy.wait_until_ready(mock_container)


class TestCompositeWaitStrategy:
    """Test the CompositeWaitStrategy class."""

    def test_composite_wait_strategy_initialization_single_strategy(self):
        """Test initialization with a single strategy."""
        log_strategy = LogMessageWaitStrategy("ready")
        composite = CompositeWaitStrategy(log_strategy)
        assert composite._strategies == [log_strategy]

    def test_composite_wait_strategy_initialization_multiple_strategies(self):
        """Test initialization with multiple strategies."""
        log_strategy = LogMessageWaitStrategy("ready")
        port_strategy = PortWaitStrategy(8080)
        file_strategy = FileExistsWaitStrategy("/tmp/test.txt")

        composite = CompositeWaitStrategy(log_strategy, port_strategy, file_strategy)
        assert composite._strategies == [log_strategy, port_strategy, file_strategy]

    def test_composite_wait_strategy_initialization_empty(self):
        """Test that empty initialization works (creates empty list)."""
        composite = CompositeWaitStrategy()
        assert composite._strategies == []

    def test_with_startup_timeout_propagates_to_child_strategies(self):
        """Test that timeout setting propagates to child strategies."""
        log_strategy = LogMessageWaitStrategy("ready")
        composite = CompositeWaitStrategy(log_strategy)
        result = composite.with_startup_timeout(30)
        assert result is composite
        assert composite._startup_timeout == 30
        # Should also propagate to child strategies
        assert log_strategy._startup_timeout == 30

    def test_with_poll_interval_propagates_to_child_strategies(self):
        """Test that poll interval setting propagates to child strategies."""
        port_strategy = PortWaitStrategy(8080)
        composite = CompositeWaitStrategy(port_strategy)
        result = composite.with_poll_interval(2.0)
        assert result is composite
        assert composite._poll_interval == 2.0
        # Should also propagate to child strategies
        assert port_strategy._poll_interval == 2.0

    def test_wait_until_ready_all_strategies_succeed(self):
        """Test that all strategies are executed when they all succeed."""
        # Create mock strategies
        strategy1 = Mock()
        strategy2 = Mock()
        strategy3 = Mock()

        composite = CompositeWaitStrategy(strategy1, strategy2, strategy3)
        mock_container = Mock()

        # All strategies should succeed
        strategy1.wait_until_ready.return_value = None
        strategy2.wait_until_ready.return_value = None
        strategy3.wait_until_ready.return_value = None

        composite.wait_until_ready(mock_container)

        # Verify all strategies were called in order
        strategy1.wait_until_ready.assert_called_once_with(mock_container)
        strategy2.wait_until_ready.assert_called_once_with(mock_container)
        strategy3.wait_until_ready.assert_called_once_with(mock_container)

    def test_wait_until_ready_first_strategy_fails(self, caplog):
        """Test that execution stops when first strategy fails."""
        strategy1 = Mock()
        strategy2 = Mock()
        strategy3 = Mock()

        composite = CompositeWaitStrategy(strategy1, strategy2, strategy3)
        mock_container = Mock()

        # First strategy fails
        strategy1.wait_until_ready.side_effect = TimeoutError("First strategy failed")

        with pytest.raises(TimeoutError, match="First strategy failed"):
            with caplog.at_level(logging.CRITICAL, logger="testcontainers.core.wait_strategies"):
                composite.wait_until_ready(mock_container)

        # Only first strategy should be called
        strategy1.wait_until_ready.assert_called_once_with(mock_container)
        strategy2.wait_until_ready.assert_not_called()
        strategy3.wait_until_ready.assert_not_called()

    def test_wait_until_ready_middle_strategy_fails(self):
        """Test that execution stops when middle strategy fails."""
        strategy1 = Mock()
        strategy2 = Mock()
        strategy3 = Mock()

        composite = CompositeWaitStrategy(strategy1, strategy2, strategy3)
        mock_container = Mock()

        # First succeeds, second fails
        strategy1.wait_until_ready.return_value = None
        strategy2.wait_until_ready.side_effect = RuntimeError("Second strategy failed")

        with pytest.raises(RuntimeError, match="Second strategy failed"):
            composite.wait_until_ready(mock_container)

        # First two strategies should be called
        strategy1.wait_until_ready.assert_called_once_with(mock_container)
        strategy2.wait_until_ready.assert_called_once_with(mock_container)
        strategy3.wait_until_ready.assert_not_called()

    @pytest.mark.parametrize(
        "strategy_types,expected_count",
        [
            (["log"], 1),
            (["log", "port"], 2),
            (["log", "port", "file"], 3),
            (["file", "log", "port", "file"], 4),
        ],
        ids=[
            "single_log_strategy",
            "log_and_port_strategies",
            "three_different_strategies",
            "four_strategies_with_duplicate_type",
        ],
    )
    def test_composite_strategy_count(self, strategy_types, expected_count):
        """Test that composite strategy handles different numbers of strategies."""
        strategies: list[WaitStrategy] = []
        for strategy_type in strategy_types:
            if strategy_type == "log":
                strategies.append(LogMessageWaitStrategy("ready"))
            elif strategy_type == "port":
                strategies.append(PortWaitStrategy(8080))
            elif strategy_type == "file":
                strategies.append(FileExistsWaitStrategy("/tmp/test.txt"))

        composite = CompositeWaitStrategy(*strategies)
        assert len(composite._strategies) == expected_count
        assert composite._strategies == strategies
