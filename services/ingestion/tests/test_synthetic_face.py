"""Tests of the SYNTHETIC face phantom (geometry, imaging model, ground truth, landmarks)."""
import numpy as np
import pytest
from scipy import ndimage as ndi

from fdt_ingestion.synthetic import rotation_direction
from fdt_ingestion.synthetic_face import LABELS, LABEL_IDS, make_face_phantom

ROI_LOWER = dict(fov_mm=(160, 120, 110), fov_center_mm=(0, -45, -58))


@pytest.fixture(scope="module")
def base():
    return make_face_phantom(spacing=(2, 2, 2), supersample=2, seed=1)


@pytest.fixture(scope="module")
def lower():
    return make_face_phantom(spacing=(1, 1, 1), supersample=2, seed=1, **ROI_LOWER)


@pytest.fixture(scope="module")
def lower_contact():
    return make_face_phantom(spacing=(1, 1, 1), supersample=2, seed=1, variant={"tooth_contact": True}, **ROI_LOWER)


def test_determinism_and_seed():
    kw = dict(spacing=(4, 4, 4), supersample=2)
    a, b = make_face_phantom(seed=3, **kw), make_face_phantom(seed=3, **kw)
    c = make_face_phantom(seed=4, **kw)
    assert np.array_equal(a.volume, b.volume) and np.array_equal(a.labels, b.labels)
    assert np.array_equal(a.labels, c.labels) and not np.array_equal(a.volume, c.volume)  # noise only


def test_fractions_sum_to_one_and_labels_consistent(base):
    tot = sum(base.occupancy(i) for i in LABELS)
    assert np.allclose(tot, 1.0, atol=1e-6)
    present = set(np.unique(base.labels).tolist())
    assert {1, 2, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18} <= present
    assert LABEL_IDS["mandible"] == 10 and LABELS[10]["anatomical_class"] == "SKELETAL"
    # label = argmax of occupancy
    occ = np.stack([base.occupancy(i) for i in (0, 1, 2, 8, 9, 10, 21)])
    sel = base.labels == 9
    assert (occ[4][sel] >= occ.max(0)[sel] - 1e-6).all()


def test_hu_of_tissues(base):
    v = base.clean
    def med(l, erode=2):
        m = ndi.binary_erosion(base.labels == l, iterations=erode)
        return float(np.median(v[m]))
    assert med(0) < -990
    assert abs(med(8) - 35) < 10
    assert 30 < float(np.median(v[base.occupancy(3) > 0.99])) < 120  # thin muscle next to bone: PSF-limited
    assert med(2, 1) < -40  # fat
    assert med(9, 1) > 300  # bone
    assert med(11, 1) > 1000  # teeth
    # noise level of the rendered image in brain
    m = ndi.binary_erosion(base.labels == 8, iterations=4)
    assert 15 < base.volume[m].std() < 26


def test_dimensions_in_documented_ranges(base):
    lm = base.landmarks
    d = lambda a, b: float(np.linalg.norm(lm[a] - lm[b]))
    assert 85 <= d("exocanthion_L", "exocanthion_R") <= 105
    assert 125 <= d("porion_L", "porion_R") <= 145
    assert 50 <= lm["nasion_soft"][2] - lm["subnasale"][2] <= 62
    assert 62 <= lm["subnasale"][2] - lm["menton_soft"][2] <= 80
    assert 85 <= d("gonion_L", "gonion_R") <= 115
    assert 40 <= d("cheilion_L", "cheilion_R") <= 58
    assert 8 <= lm["pronasale"][2] - lm["subnasale"][2] <= 22  # columella height
    assert 12 <= lm["subnasale"][1] - lm["pronasale"][1] <= 26  # nasal projection
    # head size from the skin
    body = base.labels != 0
    idx = np.argwhere(body)
    sp = np.array(base.geometry.spacing)
    ext = (idx.max(0) - idx.min(0) + 1)[::-1] * sp  # x, y, z
    assert 150 <= ext[0] <= 185  # incl. ears
    assert 195 <= ext[1] <= 230  # nose tip to occiput


def test_landmark_consistency(base):
    lm = base.landmarks
    assert set(lm) >= {"glabella_soft", "nasion_soft", "pronasale", "subnasale", "labrale_superius",
                       "labrale_inferius", "stomion", "pogonion_soft", "menton_soft", "exocanthion_L", "exocanthion_R",
                       "cheilion_L", "cheilion_R", "tragion_L", "tragion_R", "nasion", "ANS", "A_point", "B_point",
                       "pogonion", "menton", "gonion_L", "gonion_R", "condylion_L", "condylion_R", "orbitale_L",
                       "orbitale_R", "porion_L", "porion_R"}
    # pronasale is the most anterior point of the whole skin
    P, _ = base.sample_surface("skin", 20000, seed=2)
    assert P[:, 1].min() >= lm["pronasale"][1] - 0.1
    # pogonion' is the most anterior soft-tissue point of the chin within its neighbourhood
    near = P[(np.abs(P[:, 0]) < 6) & (P[:, 2] < lm["labrale_inferius"][2] - 14) & (P[:, 2] > lm["menton_soft"][2] + 4)]
    assert near[:, 1].min() >= lm["pogonion_soft"][1] - 0.3
    # ordering along the face (z decreasing): nasion' > pronasale > subnasale > stomion > pogonion' > menton'
    zs = [lm[k][2] for k in ("nasion_soft", "pronasale", "subnasale", "labrale_superius", "stomion",
                             "labrale_inferius", "pogonion_soft", "menton_soft")]
    assert all(a > b for a, b in zip(zs, zs[1:]))
    # soft tissue is anterior to its hard counterpart
    for s, h in (("pogonion_soft", "pogonion"), ("nasion_soft", "nasion")):
        assert lm[s][1] < lm[h][1] - 3
    # hard-tissue pogonion is the most anterior mandibular point
    Pm, _ = base.sample_surface("mandible", 20000, seed=2, roi=(np.array([-30, -110, -110]), np.array([30, -60, -60])))
    assert Pm[:, 1].min() >= lm["pogonion"][1] - 0.2
    # symmetry of bilateral landmarks within the designed asymmetry (a few mm)
    for a in ("gonion", "condylion", "orbitale", "porion", "exocanthion", "tragion", "cheilion"):
        l, r = lm[f"{a}_L"], lm[f"{a}_R"]
        assert abs(l[0] + r[0]) < 4.0 and abs(l[1] - r[1]) < 2.5 and abs(l[2] - r[2]) < 2.5, a
    # landmarks lie on their surfaces
    for k, st in (("pogonion", "mandible"), ("nasion", "skull"), ("gonion_L", "mandible"), ("porion_L", "skull")):
        assert abs(base.field_value(st, lm[k][None])[0]) < 0.1, k
    for k in ("pronasale", "pogonion_soft", "glabella_soft", "tragion_L"):
        assert abs(base.field_value("skin", lm[k][None])[0]) < 0.1, k


def test_asymmetry_present_and_removable():
    kw = dict(spacing=(4, 4, 4), supersample=1, fov_mm=(160, 120, 110), fov_center_mm=(0, -45, -58))
    a = make_face_phantom(**kw)
    s = make_face_phantom(variant={"asymmetry": 0.0}, **kw)
    ma = a.mask("mandible").astype(float)
    ms = s.mask("mandible").astype(float)
    x = (np.arange(a.shape[2]) - (a.shape[2] - 1) / 2)
    cx_a = (ma.sum((0, 1)) * x).sum() / ma.sum()
    cx_s = (ms.sum((0, 1)) * x).sum() / ms.sum()
    assert abs(cx_a - cx_s) * 4 > 0.2  # chin deviation moves the mandible centroid toward +x (left)
    assert cx_a > cx_s


def test_mandible_skull_separate_vs_contact(lower, lower_contact):
    st = np.ones((3, 3, 3))
    def mixed(ph):
        bone = ph.mask("skull", "mandible", "teeth_upper", "teeth_lower")
        lab, n = ndi.label(bone, structure=st)
        mand = set(np.unique(lab[ph.mask("mandible")]).tolist()) - {0}
        skull = set(np.unique(lab[ph.mask("skull")]).tolist()) - {0}
        return mand & skull
    assert not mixed(lower)
    assert mixed(lower_contact)  # teeth in contact fuse the lower and upper jaw in the ground truth
    # joint gap: min distance skull <-> mandible >= 2 mm in the phantom
    dist = ndi.distance_transform_edt(~lower.mask("skull"), sampling=lower.geometry.spacing[::-1])
    assert dist[lower.mask("mandible")].min() >= 2.0


def test_sampler_accuracy_and_normals(base):
    roi = (np.array([-40, -110, -105]), np.array([40, -60, -60]))
    for st in ("mandible", "bone"):
        P, N = base.sample_surface(st, 3000, seed=0, roi=roi)
        assert len(P) > 2500
        F = base.field_value(st, P)
        gn = np.linalg.norm(np.stack([(base.field_value(st, P + e) - base.field_value(st, P - e)) / 0.02
                                      for e in np.eye(3) * 0.01], 1), axis=1)
        assert (np.abs(F) / gn).max() < 0.02  # on the zero set (target <= 0.02 mm; in practice ~1e-6)
        # straddle test with the returned normals
        assert (base.field_value(st, P + 0.02 * N) > 0).all() and (base.field_value(st, P - 0.02 * N) < 0).all()
        assert np.allclose(np.linalg.norm(N, axis=1), 1.0)


def test_thickness_at_pogonion(base):
    lm = base.landmarks
    P, N = base.sample_surface("skin", 4000, seed=3, roi=(lm["pogonion_soft"] - 3, lm["pogonion_soft"] + 3))
    t = base.thickness_at(P, N)
    assert np.isfinite(t).all() and 6.0 < np.median(t) < 14.0
    p2, n2 = base.sample_surface("skin", 3000, seed=4, roi=(lm["pogonion_soft"] - 1, lm["pogonion_soft"] + 1))
    assert np.nanmedian(base.thickness_at(p2, n2)) == pytest.approx(11.0, abs=2.5)


def test_mr_same_geometry(base):
    mr = base.acquire(spacing=(2, 2, 2), modality="MR_T1", supersample=2)
    assert mr.modality == "MR_T1" and mr.volume.shape == base.volume.shape
    assert np.array_equal(mr.labels, base.labels)
    for l in (1, 2, 8, 9):
        assert np.allclose(mr.occupancy(l), base.occupancy(l))
    f = mr.clean
    m = lambda l: float(np.median(f[ndi.binary_erosion(mr.labels == l, iterations=2)]))
    assert m(2) > m(8) > 0  # fat brighter than brain in T1
    assert m(0) < 5  # air has no signal
    assert (mr.volume >= 0).all()


def test_acquire_anisotropic_and_rotated(base):
    D = rotation_direction(20, 8, -12)
    ph = base.acquire(spacing=(2, 2, 3), direction=D, supersample=2)
    assert np.allclose(ph.geometry.direction, D)
    tot = sum(ph.occupancy(i) for i in LABELS)
    assert np.allclose(tot, 1.0, atol=1e-6)
    # same head volume as the axis-aligned acquisition (partial-volume accurate)
    v0 = sum(base.occupancy(i).sum() for i in LABELS if i != 0) * 8.0
    v1 = sum(ph.occupancy(i).sum() for i in LABELS if i != 0) * 2 * 2 * 3
    assert abs(v1 - v0) / v0 < 0.01


def test_variants_change_shape():
    kw = dict(spacing=(4, 4, 4), supersample=1)
    b = make_face_phantom(**kw)
    nose = make_face_phantom(variant={"nose_size": 1.25}, **kw)
    assert nose.landmarks["pronasale"][1] < b.landmarks["pronasale"][1] - 3
    chin = make_face_phantom(variant={"chin_projection_mm": 4.0}, **kw)
    assert chin.landmarks["pogonion"][1] == pytest.approx(b.landmarks["pogonion"][1] - 4.0, abs=0.6)
    tall = make_face_phantom(variant={"lower_face_height_mm": 6.0}, **kw)
    assert tall.landmarks["menton"][2] < b.landmarks["menton"][2] - 3.5
    thick = make_face_phantom(variant={"pog_soft_tissue_mm": 15.0}, **kw)
    assert thick.landmarks["pogonion_soft"][1] < b.landmarks["pogonion_soft"][1] - 3
    with pytest.raises(KeyError):
        make_face_phantom(variant={"nonsense": 1}, **kw)
    open_ = make_face_phantom(variant={"mouth_open_deg": 12.0}, **kw)
    assert open_.landmarks["menton"][2] < b.landmarks["menton"][2] - 5
    hr = make_face_phantom(variant={"headrest": True}, **kw)
    assert (hr.labels == LABEL_IDS["headrest"]).any()
    # headrest touches the occiput: connected to the head in a >-300 HU threshold
    lab, _ = ndi.label(hr.volume > -300, structure=np.ones((3, 3, 3)))
    assert len(set(np.unique(lab[hr.labels == LABEL_IDS["headrest"]])) - {0}) == 1
    assert set(np.unique(lab[hr.labels == 1])) - {0} == set(np.unique(lab[hr.labels == LABEL_IDS["headrest"]])) - {0}


def test_fov_truncation_and_streaks():
    ph = make_face_phantom(spacing=(4, 4, 4), supersample=1, fov_mm=(160, 150, 90), fov_center_mm=(0, -20, 40),
                           variant={"metal_streaks": True})
    assert ph.volume.shape[0] == pytest.approx(90 / 4, abs=2)
    assert ph.volume.max() > 2500  # metal restorations
    ref = make_face_phantom(spacing=(4, 4, 4), supersample=1, fov_mm=(160, 150, 90), fov_center_mm=(0, -20, 40))
    assert not np.array_equal(ph.volume, ref.volume)


def test_writers(tmp_path, base):
    paths = base.write(tmp_path, stem="fp")
    import SimpleITK as sitk
    img = sitk.ReadImage(str(paths["nifti"]))
    assert img.GetSize() == base.volume.shape[::-1]
    lab = sitk.GetArrayFromImage(sitk.ReadImage(str(paths["labels"])))
    assert np.array_equal(lab, base.labels)
    import json
    side = json.loads(paths["sidecar"].read_text())
    assert side["labels"]["fp_labels.nii.gz"]["10"]["structure"] == "mandible"
    lm = json.loads(paths["landmarks"].read_text())
    assert "pogonion" in lm["landmarks"] and lm["frame"] == "LPS"
    assert paths["zip"].exists()
