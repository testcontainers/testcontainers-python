# Elasticsearch

Since testcontainers-python <a href="https://github.com/testcontainers/testcontainers-python/releases/tag/v4.6.0"><span class="tc-version">:material-tag: v4.6.0</span></a>

## Introduction

The Testcontainers module for Elasticsearch.

## Adding this module to your project dependencies

Install Testcontainers and an Elasticsearch 8.x client to run the example:

```bash
pip install "testcontainers[elasticsearch]" "elasticsearch>=8,<9"
```

## Usage example

Use the container host and mapped port to build the client URL.
`ElasticSearchContainer` does not have a `get_url()` method.

<!--codeinclude-->

[Creating an Elasticsearch container](elasticsearch_example.py)

<!--/codeinclude-->
