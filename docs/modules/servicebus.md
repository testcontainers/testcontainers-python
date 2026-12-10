# Azure Service Bus

Since testcontainers-python <a href="https://github.com/testcontainers/testcontainers-python/releases/tag/v4.16.0"><span class="tc-version">:material-tag: v4.16.0</span></a>

## Introduction

The Testcontainers module for the [Azure Service Bus emulator](https://learn.microsoft.com/en-us/azure/service-bus-messaging/overview-emulator).

The emulator stores its state in SQL Server. Unless you pass one with `with_mssql_container()`, the module starts a
SQL Server container (`mcr.microsoft.com/mssql/server:2022-CU14-ubuntu-22.04`) on a new network, and removes both on stop.

The emulator requires you to accept its [license agreement](https://github.com/Azure/azure-service-bus-emulator-installer/blob/main/EMULATOR_EULA.txt)
with `with_accept_license_agreement()`.

## Adding this module to your project dependencies

Please run the following command to add the Azure Service Bus module to your python dependencies:

```bash
pip install testcontainers[servicebus] azure-servicebus
```

## Usage example

<!--codeinclude-->

[Sending and receiving with the Service Bus emulator](servicebus_example.py)

<!--/codeinclude-->

## Configuration

The emulator ships a [default configuration](https://learn.microsoft.com/en-us/azure/service-bus-messaging/test-locally-with-service-bus-emulator#interact-with-the-emulator)
with a queue `queue.1` and a topic `topic.1` with the subscription `subscription.1`.
To define your own entities, pass a `Config.json` path or its content as a dict to `with_config()`.
The file is copied into the container before it starts, so it also works with a remote Docker daemon.

## Known limitations

- The Python SDK's `ServiceBusAdministrationClient` doesn't work against the emulator: it always uses https, and the
  emulator's management endpoint (port 5300) is plain http. Senders, receivers and processors work.
- The SQL Server images are amd64 only. On Apple Silicon, turn on "Use Rosetta for x86_64/amd64 emulation" in
  Docker Desktop: SQL Server crashes under qemu emulation.
