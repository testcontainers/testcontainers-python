# Copying Data into Containers

Use `DockerContainer` to copy a file, a directory, or bytes into a container. The method to use depends on when the container needs the files.

## Copy before startup

Use `with_copy_into_container` for files the entrypoint or startup command needs. Testcontainers creates the container, copies the queued files, and then starts it.

```python
from testcontainers.core.container import DockerContainer

container = DockerContainer("alpine:3.22", command=["cat", "/tmp/config.txt"])
container.with_copy_into_container(b"test configuration\n", "/tmp/config.txt")

with container:
    assert container.wait() == 0
    stdout, _ = container.get_logs()
    assert stdout == b"test configuration\n"
```

Call `with_copy_into_container` once per file to prepare multiple files for startup.

## Copy into a running container

Use `copy_into_container` after the container has started. Pass bytes for in-memory contents or a `pathlib.Path` for a local file or directory. For bytes or a file, give the full destination filename and use `mode` to set its permissions (the default is `0o644`).

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from testcontainers.core.container import DockerContainer

with TemporaryDirectory() as tmp_dir:
    source = Path(tmp_dir) / "settings.txt"
    source.write_bytes(b"test settings\n")

    with DockerContainer("alpine:3.22", command=["sleep", "60"]) as container:
        container.copy_into_container(source, "/tmp/settings.txt", mode=0o600)
        result = container.exec(["cat", "/tmp/settings.txt"])
        assert result.exit_code == 0
        assert result.output == b"test settings\n"
```

## Copy a directory

When the source is a directory, the destination names its parent directory in the container. Copying a local directory named `fixtures` to `/tmp/test-data` creates `/tmp/test-data/fixtures`. The directory and its contents keep their source permissions.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from testcontainers.core.container import DockerContainer

with TemporaryDirectory() as tmp_dir:
    fixtures = Path(tmp_dir) / "fixtures"
    fixtures.mkdir()
    (fixtures / "sample.txt").write_bytes(b"fixture contents\n")

    with DockerContainer("alpine:3.22", command=["sleep", "60"]) as container:
        container.copy_into_container(fixtures, "/tmp/test-data")
        result = container.exec(["cat", "/tmp/test-data/fixtures/sample.txt"])
        assert result.exit_code == 0
        assert result.output == b"fixture contents\n"
```
