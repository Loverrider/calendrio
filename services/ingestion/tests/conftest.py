import numpy as np
import pytest

from fdt_ingestion.synthetic import make_head_phantom


@pytest.fixture(scope="session")
def phantom():
    return make_head_phantom(shape_zyx=(48, 56, 48), spacing=(3.0, 3.0, 3.0), seed=1)


@pytest.fixture(scope="session")
def phantom_aniso():
    return make_head_phantom(shape_zyx=(48, 56, 48), spacing=(3.0, 3.0, 3.0), anisotropic=True, seed=2)
