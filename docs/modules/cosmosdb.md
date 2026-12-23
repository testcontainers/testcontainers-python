# CosmosDB

Since testcontainers-python <a href="https://github.com/testcontainers/testcontainers-python/releases/tag/v4.7.0"><span class="tc-version">:material-tag: v4.7.0</span></a>

## Introduction

The Testcontainers module for Azure Cosmos DB.

## Adding this module to your project dependencies

Please run the following command to add the CosmosDB module to your python dependencies:

```bash
pip install 'testcontainers[cosmosdb]'
```

## Usage example

<!--codeinclude-->

[Creating a CosmosDB container](cosmosdb_example.py)

<!--/codeinclude-->

## Features

- Multi-model database support (document, key-value, wide-column, graph)
- SQL-like query language
- Automatic indexing
- Partitioning support
- Global distribution
- Built-in aggregation functions
- Container management
- Document CRUD operations

## Configuration

The NoSQL emulator container accepts these options:

- `image`: Emulator image. Defaults to `mcr.microsoft.com/cosmosdb/linux/azure-cosmos-emulator:latest`.
- `bind_ports`: Bind the emulator ports to the same ports on the Docker host. Defaults to
  `True`. Set it to `False` to let Docker assign host ports.
- `partition_count`: Partition count for the emulator.
- `enable_data_persistence`: Enable emulator data persistence. Defaults to `False`.
- `key`: Authentication key. Defaults to the standard emulator key.

## Emulator image compatibility

`CosmosDBNoSQLEndpointContainer` supports the standard emulator image. Its startup
checks expect the HTTPS Data Explorer endpoint on the NoSQL port and read the
emulator certificate from the standard image's file layout.

The Linux vNext emulator uses HTTP by default and serves Data Explorer on a
separate port. Passing a vNext image through `image=` or
`AZURE_COSMOS_EMULATOR_IMAGE` is unsupported by this wrapper. For vNext
integration tests, follow the [Microsoft vNext emulator guide](https://learn.microsoft.com/en-us/azure/cosmos-db/emulator-linux)
to start the image and connect directly with your SDK.
