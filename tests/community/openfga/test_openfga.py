from sys import version_info

import pytest

from testcontainers.community.openfga import OpenFGAContainer


def test_openfga():
    if version_info < (3, 10):
        with pytest.raises(NotImplementedError):
            _test_openfga()
    else:
        _test_openfga()


def _test_openfga() -> None:
    with OpenFGAContainer("openfga/openfga:v1.8.4") as openfga:
        with openfga.get_client() as client:
            assert client.list_stores().stores == []


@pytest.mark.asyncio
@pytest.mark.parametrize("preshared_keys", [None, ["test-key"]])
async def test_openfga_async_client(preshared_keys):
    with OpenFGAContainer("openfga/openfga:v1.8.4", preshared_keys=preshared_keys) as openfga:
        async with openfga.get_async_client() as client:
            assert (await client.list_stores()).stores == []
