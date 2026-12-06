# RabbitMQ

Since testcontainers-python <a href="https://github.com/testcontainers/testcontainers-python/releases/tag/v4.6.0"><span class="tc-version">:material-tag: v4.6.0</span></a>

## Introduction

The Testcontainers module for RabbitMQ.

## Adding this module to your project dependencies

Please run the following command to add the RabbitMQ module to your python dependencies:

```bash
pip install "testcontainers[rabbitmq]"
```

## Usage example

The example publishes a JSON message to a direct exchange, reads it from a bound queue, and acknowledges it.

<!--codeinclude-->

[Creating a RabbitMQ container](rabbitmq_example.py)

<!--/codeinclude-->
