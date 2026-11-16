import pytest

from fdt_ingestion.synthetic import make_head_phantom


@pytest.fixture(scope="session")
def recon_phantom():
    return make_head_phantom(shape_zyx=(64, 72, 64), spacing=(2.5, 2.5, 2.5), seed=3)
