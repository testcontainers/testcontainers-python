from pathlib import Path
from tempfile import TemporaryDirectory

import docker
import requests

from testcontainers.community.registry import DockerRegistryContainer


def basic_example():
    with DockerRegistryContainer() as registry, TemporaryDirectory() as build_dir:
        address = registry.get_registry()
        repository = f"{address}/example"
        tag = "test"
        image = f"{repository}:{tag}"

        build_path = Path(build_dir)
        (build_path / "Dockerfile").write_text("FROM scratch\nCOPY hello.txt /hello.txt\n")
        (build_path / "hello.txt").write_text("Hello, registry!\n")

        client = docker.from_env()
        try:
            client.images.build(path=build_dir, tag=image, rm=True)
            try:
                for event in client.images.push(repository, tag=tag, stream=True, decode=True):
                    if "error" in event:
                        raise RuntimeError(event["error"])

                response = requests.get(f"http://{address}/v2/example/tags/list", timeout=5)
                response.raise_for_status()
                print(f"Registry tags: {response.json()['tags']}")
            finally:
                client.images.remove(image)
        finally:
            client.close()


if __name__ == "__main__":
    basic_example()
