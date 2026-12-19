# Wait Strategies

Use a wait strategy to tell Testcontainers when a service is ready for your test.
Attach it with `DockerContainer.waiting_for()` before calling `start()` or entering
the container's context manager. If you are migrating an older example,
`DockerContainer` is the replacement for `GenericContainer`.

## TCP Port

Use `PortWaitStrategy` when opening a TCP connection is enough. Give both
`with_exposed_ports()` and the strategy the port inside the container.
Testcontainers resolves the mapped host port for you.

```python
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import PortWaitStrategy

with (
    DockerContainer("nginx:alpine")
    .with_exposed_ports(80)
    .waiting_for(PortWaitStrategy(80))
) as container:
    port = container.get_exposed_port(80)
```

## HTTP Endpoint

Use `HttpWaitStrategy` when readiness depends on an HTTP response. This example
waits for nginx to return HTTP 200 from its root path.

```python
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import HttpWaitStrategy

with (
    DockerContainer("nginx:alpine")
    .with_exposed_ports(80)
    .waiting_for(HttpWaitStrategy(80, "/").for_status_code(200))
) as container:
    port = container.get_exposed_port(80)
```

For a service with a dedicated health endpoint, pass its path, such as
`/health`, as the second argument to `HttpWaitStrategy`.

## Log Message

Use `LogMessageWaitStrategy` when the service writes a known readiness message.

```python
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

with DockerContainer("redis:alpine").waiting_for(
    LogMessageWaitStrategy("Ready to accept connections")
) as container:
    pass
```

The strategy checks both stdout and stderr and succeeds when either matches.
Set `predicate_streams_and=True` if the message must appear in both streams.

## Command Inside the Container

Use `ExecWaitStrategy` when the image has a command that reports readiness
through its exit code.

```python
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import ExecWaitStrategy

with DockerContainer("redis:alpine").waiting_for(
    ExecWaitStrategy(["redis-cli", "ping"])
) as container:
    pass
```

## Built-in Readiness Checks

Service-specific classes such as `RedisContainer` and `PostgresContainer`
already wait for their service to be ready when you start them.

## Timeouts and Polling

The default startup timeout is 120 seconds and the default poll interval is
one second. Set a per-strategy override when a service needs more time.

```python
from testcontainers.core.wait_strategies import HttpWaitStrategy

wait = HttpWaitStrategy(80, "/").with_startup_timeout(60).with_poll_interval(0.5)
```

For process-wide defaults, `TC_MAX_TRIES` and `TC_POOLING_INTERVAL` determine
the startup timeout as attempts multiplied by the interval in seconds.
`TC_POOLING_INTERVAL` also controls the default poll interval.
