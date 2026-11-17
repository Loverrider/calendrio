import os

os.environ.setdefault("OMP_NUM_THREADS", "2")

import numpy as np
import pytest
from scipy.ndimage import gaussian_filter

from fdt_ingestion.synthetic import make_head_phantom
from fdt_registration import Volume, set_max_threads

set_max_threads(2)


@pytest.fixture(scope="session")
def phantom():
    """Isotropic 4 mm head phantom (HU, float32) + labels."""
    vol, lab, g = make_head_phantom(shape_zyx=(40, 48, 40), spacing=(4, 4, 4), seed=1)
    return Volume(vol.astype(np.float32), g.spacing, g.origin, g.direction), lab


@pytest.fixture(scope="session")
def textured():
    """5 mm phantom with smooth internal texture (needed to constrain deformable registration) + labels."""
    vol, lab, g = make_head_phantom(shape_zyx=(32, 38, 32), spacing=(5, 5, 5), seed=1)
    tex = gaussian_filter(np.random.default_rng(0).normal(size=vol.shape), 1.2)
    tex = tex / tex.std() * 60
    return Volume(vol.astype(np.float32) + np.where(lab == 1, tex, 0).astype(np.float32), g.spacing, g.origin, g.direction), lab


