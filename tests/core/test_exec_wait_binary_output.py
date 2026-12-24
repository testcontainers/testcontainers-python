from unittest.mock import Mock

import pytest

from testcontainers.core.wait_strategies import ExecWaitStrategy


def test_successful_exec_with_non_utf8_output_is_ready():
    container = Mock()
    container.exec.return_value = Mock(exit_code=0, output=b"ready\xff")
    strategy = ExecWaitStrategy(["check-ready"]).with_startup_timeout(0.05).with_poll_interval(0.001)

    strategy.wait_until_ready(container)

    container.exec.assert_called_once_with(["check-ready"])


def test_failed_exec_preserves_non_utf8_output_in_timeout():
    container = Mock()
    container.exec.return_value = Mock(exit_code=1, output=b"not ready\xff")
    strategy = ExecWaitStrategy(["check-ready"]).with_startup_timeout(0.01).with_poll_interval(0.001)

    with pytest.raises(TimeoutError, match="Last output: not ready\ufffd"):
        strategy.wait_until_ready(container)
