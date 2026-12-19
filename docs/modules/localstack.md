# LocalStack

Since testcontainers-python <a href="https://github.com/testcontainers/testcontainers-python/releases/tag/v4.6.0"><span class="tc-version">:material-tag: v4.6.0</span></a>

## Introduction

The Testcontainers module for LocalStack.

## Adding this module to your project dependencies

Please run the following command to add the LocalStack module to your python dependencies:

```bash
pip install testcontainers[localstack] boto3
```

## Authentication for newer images

`LocalStackContainer()` uses `localstack/localstack:2.0.1` by default.
When you select a newer image that requires authentication, set
`LOCALSTACK_AUTH_TOKEN` in your environment or CI secrets and forward it
into the container before starting it:

```python
import os

from testcontainers.community.localstack import LocalStackContainer

with LocalStackContainer(image="localstack/localstack:latest").with_env(
    "LOCALSTACK_AUTH_TOKEN", os.environ["LOCALSTACK_AUTH_TOKEN"]
) as localstack:
    endpoint_url = localstack.get_url()
```

See the [LocalStack authentication guide](https://docs.localstack.cloud/aws/getting-started/auth-token/)
for token setup.

## Usage example

<!--codeinclude-->

[Creating a LocalStack container](localstack_example.py)

<!--/codeinclude-->
