# K3s

Since testcontainers-python <a href="https://github.com/testcontainers/testcontainers-python/releases/tag/v4.6.0"><span class="tc-version">:material-tag: v4.6.0</span></a>

## Introduction

The Testcontainers module for K3s.

## Adding this module to your project dependencies

Please run the following command to add the K3s module to your python dependencies:

```bash
pip install 'testcontainers[k3s]'
```

## Usage example

<!--codeinclude-->

[Creating a K3s container](k3s_example.py)

<!--/codeinclude-->

## Docker connection mode

`K3SContainer` needs the Docker host address during construction to configure the
K3s server. The `bridge_ip` and `gateway_ip` modes need a running container to
resolve that address and can fail with `Container is not started`.

If your test runner can reach the Docker host and its published ports, run the
K3s tests with `docker_host` mode:

```sh
TESTCONTAINERS_CONNECTION_MODE=docker_host python k3s_example.py
```

Set this before importing Testcontainers. The setting applies to all containers
in that process. See [connection modes](../features/networking.md#connection-modes)
for more on how Testcontainers selects a mode.
