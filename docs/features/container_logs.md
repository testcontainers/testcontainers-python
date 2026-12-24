# Container logs

## Wait for a startup message

Use `LogMessageWaitStrategy` to wait for a message while the container starts.
After startup, `DockerContainer.get_logs()` returns stdout and stderr separately
as bytes.

```python
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

app = DockerContainer("alpine:3.22").with_command(
    ["sh", "-c", "echo ready; echo diagnostic >&2; sleep 10"]
)
with app.waiting_for(LogMessageWaitStrategy("ready")) as container:
    stdout, stderr = container.get_logs()
    assert b"ready" in stdout
    print(stderr.decode(errors="replace"))
```

## Follow a running command

The wrapped Docker SDK container exposes a streaming `logs()` method. The
following example forwards the job's stdout and stderr to Python's logging
module. The iterator includes earlier output and follows new output until the
container exits. Close it if you stop reading early.

```python
import logging
from contextlib import closing

from testcontainers.core.container import DockerContainer

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("container")
job = DockerContainer("alpine:3.22").with_command(
    ["sh", "-c", "echo starting; sleep 1; echo finished >&2"]
)
with job as container:
    docker_container = container.get_wrapped_container()
    with closing(docker_container.logs(stream=True, follow=True)) as stream:
        for chunk in stream:
            logger.info("%s", chunk.decode(errors="replace").rstrip("\n"))
```

The streaming call combines both output streams by default. Pass
`stderr=False` for stdout only, or `stdout=False` for stderr only.

## Filter previously recorded logs

Use the wrapped container when you need Docker log options such as
`timestamps`, `since` (Unix time in seconds), or `tail`.

```python
from time import time

from testcontainers.core.container import DockerContainer

job = DockerContainer("alpine:3.22").with_command(["sh", "-c", "echo one; echo two"])
with job as container:
    docker_container = container.get_wrapped_container()
    docker_container.wait()
    recent = docker_container.logs(since=int(time()) - 60, tail=1, timestamps=True)
    assert recent.rstrip().endswith(b"two")
```

If output is missing, check the container state and Docker logging driver. An
application that buffers its own stdout may also delay when Docker receives it.
