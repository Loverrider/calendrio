"""GIPL (.gipl / .gipl.gz) ingestion using a tiny SimpleITK-written file."""
import numpy as np
import pytest
import SimpleITK as sitk

from fdt_ingestion import ingest_paths
from fdt_ingestion.sniff import sniff


def _write(path, shape=(6, 8, 10), spacing=(0.5, 0.75, 1.25)):
    rng = np.random.default_rng(0)
    arr = rng.integers(-500, 2000, size=shape).astype(np.int16)
    img = sitk.GetImageFromArray(arr)
    img.SetSpacing(spacing)
    sitk.WriteImage(img, str(path))
    return arr


def test_sniff_gipl_gz_and_plain(tmp_path):
    _write(tmp_path / "a.gipl.gz")
    _write(tmp_path / "b.gipl")
    assert sniff(tmp_path / "a.gipl.gz") == "gipl"
    assert sniff(tmp_path / "b.gipl") == "gipl"


def test_ingest_gipl_gz_geometry_and_values(tmp_path):
    arr = _write(tmp_path / "scan.gipl.gz")
    res = ingest_paths([tmp_path / "scan.gipl.gz"], tmp_path / "work")
    assert len(res.volumes) == 1, [i.message for i in res.issues]
    (sid, vol), = res.volumes.items()
    assert vol.array.shape == arr.shape and vol.array.dtype == np.int16
    np.testing.assert_array_equal(vol.array, arr)
    np.testing.assert_allclose(vol.spacing, (0.5, 0.75, 1.25), atol=1e-5)
    rec = res.source(sid)
    assert rec.metadata["native_format"] == "GIPL"
    codes = {i.code for i in res.issues}
    assert "GIPL_ORIENTATION_ASSUMED" in codes and "PARSE_ERROR" not in codes


@pytest.mark.parametrize("suffix", (".gipl", ".gipl.gz"))
def test_ingest_gipl_with_wrong_extension(tmp_path, suffix):
    original = tmp_path / ("scan" + suffix)
    arr = _write(original)
    (tmp_path / "renamed.bin").write_bytes(original.read_bytes())
    res = ingest_paths([tmp_path / "renamed.bin"], tmp_path / "work")
    assert len(res.volumes) == 1, [i.message for i in res.issues]
    np.testing.assert_array_equal(next(iter(res.volumes.values())).array, arr)


def test_corrupt_gipl_is_an_error_not_a_crash(tmp_path):
    _write(tmp_path / "scan.gipl")
    data = (tmp_path / "scan.gipl").read_bytes()
    (tmp_path / "trunc.gipl").write_bytes(data[:300])
    res = ingest_paths([tmp_path / "trunc.gipl"], tmp_path / "work")
    assert not res.volumes
    assert any(i.severity.value == "ERROR" for i in res.issues)
