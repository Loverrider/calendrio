import struct
from pathlib import Path

import numpy as np
import pytest

from parted_engine import groom as g

FIXTURE = Path(__file__).resolve().parents[2] / "schema" / "fixtures" / "groom-small.bin"


def fixture_bytes() -> bytes:
    """The shared fixture of schema/README.md, packed by hand with struct (not with the engine writer)."""
    out = b"PGRM" + struct.pack("<IIII", 1, 2, 5, 0)
    out += struct.pack("<2I", 3, 2)
    out += struct.pack("<15f", 0, 0, 0, 0, 0.1, 0, 0, 0.2, 0.05, 0.1, 0, 0, 0.1, 0.1, 0)
    out += struct.pack("<5f", 0.004, 0.003, 0.001, 0.002, 0.001)
    out += struct.pack("<4f", 0.25, 0.5, 0.75, 0.5)
    out += struct.pack("<2I", 7, 42)
    return out


def check_fixture(groom: g.Groom) -> None:
    assert groom.curve_count == 2 and groom.point_count == 5
    assert groom.counts.tolist() == [3, 2]
    np.testing.assert_allclose(
        groom.positions, [[0, 0, 0], [0, 0.1, 0], [0, 0.2, 0.05], [0.1, 0, 0], [0.1, 0.1, 0]], rtol=0, atol=1e-7
    )
    np.testing.assert_allclose(groom.radius, [0.004, 0.003, 0.001, 0.002, 0.001], rtol=1e-6)
    np.testing.assert_allclose(groom.root_uv, [[0.25, 0.5], [0.75, 0.5]])
    assert groom.seed.tolist() == [7, 42]


def test_hand_built_bytes_decode_and_size_formula():
    data = fixture_bytes()
    assert len(data) == 132 == g.expected_size(2, 5)
    check_fixture(g.decode_groom(data))


def test_encoder_matches_hand_built_bytes():
    assert g.encode_groom(g.decode_groom(fixture_bytes())) == fixture_bytes()


@pytest.mark.skipif(not FIXTURE.exists(), reason="schema/fixtures/groom-small.bin not written yet")
def test_shared_fixture_file():
    data = FIXTURE.read_bytes()
    assert len(data) == 132
    check_fixture(g.decode_groom(data))
    assert data == fixture_bytes()


def test_round_trip(tmp_path):
    rng = np.random.default_rng(3)
    counts = rng.integers(2, 9, size=40).astype(np.uint32)
    p = int(counts.sum())
    groom = g.Groom(counts, rng.normal(size=(p, 3)).astype(np.float32), rng.uniform(0, 0.01, p).astype(np.float32),
                    rng.uniform(size=(40, 2)).astype(np.float32), rng.integers(0, 2**32, 40, dtype=np.uint32))
    f = tmp_path / "groom.bin"
    g.write_groom(f, groom)
    assert f.stat().st_size == g.expected_size(40, p)
    back = g.read_groom(f)
    for name in ("counts", "positions", "radius", "root_uv", "seed"):
        np.testing.assert_array_equal(getattr(back, name), getattr(groom, name))


def test_empty_groom_round_trip():
    empty = g.Groom(np.zeros(0, "<u4"), np.zeros((0, 3), "<f4"), np.zeros(0, "<f4"), np.zeros((0, 2), "<f4"),
                    np.zeros(0, "<u4"))
    data = g.encode_groom(empty)
    assert len(data) == 20
    assert g.decode_groom(data).curve_count == 0


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda d: b"XXXX" + d[4:], "magic"),
        (lambda d: d[:4] + struct.pack("<I", 2) + d[8:], "version"),
        (lambda d: d[:16] + struct.pack("<I", 1) + d[20:], "flags"),
        (lambda d: d[:-1], "size"),
        (lambda d: d + b"\x00", "size"),
        (lambda d: d[:8], "short"),
        (lambda d: d[:10], "short"),
        (lambda d: d[:20] + struct.pack("<2I", 4, 1) + d[28:], "points"),  # counts sum 5 ok but min < 2
        (lambda d: d[:20] + struct.pack("<2I", 2, 2) + d[28:], "sum"),
    ],
)
def test_rejects_corrupt(mutate, message):
    with pytest.raises(g.GroomError, match=message):
        g.decode_groom(mutate(fixture_bytes()))


def test_rejects_non_finite_and_negative_radius():
    base = bytearray(fixture_bytes())
    bad = bytearray(base)
    struct.pack_into("<f", bad, 28, float("nan"))
    with pytest.raises(g.GroomError, match="non-finite"):
        g.decode_groom(bytes(bad))
    bad = bytearray(base)
    struct.pack_into("<f", bad, 28 + 60, -1.0)
    with pytest.raises(g.GroomError, match="negative"):
        g.decode_groom(bytes(bad))


def test_encoder_rejects_short_curve():
    with pytest.raises(g.GroomError):
        g.encode_groom(g.Groom(np.array([1], "<u4"), np.zeros((1, 3), "<f4"), np.zeros(1, "<f4"),
                               np.zeros((1, 2), "<f4"), np.zeros(1, "<u4")))
