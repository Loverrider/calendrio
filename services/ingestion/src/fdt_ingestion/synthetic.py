"""SYNTHETIC test/demo data generators.

EVERYTHING in this module is SYNTHETIC. The head phantom is an analytic arrangement of ellipsoids with
HU-like values; it is NOT patient data, NOT anatomically accurate and must never be used to draw clinical
conclusions. DICOM files written here carry FAKE PHI (patient name/ID/birth date, institution, physician)
on purpose so that PHI filtering can be tested.

Conventions: arrays are [z, y, x]; geometry is LPS mm (+x Left, +y Posterior, +z Superior); the
phantom's anterior direction is -y.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

import numpy as np
import SimpleITK as sitk

FAKE_PHI = {
    "PatientName": "DOE^JANE^Q",
    "PatientID": "PHI-ID-998877",
    "PatientBirthDate": "19700102",
    "InstitutionName": "Fictional General Hospital",
    "ReferringPhysicianName": "SMITH^JOHN",
    "PerformingPhysicianName": "WILLIAMS^ANNE",
    "OperatorsName": "TECH^TOM",
    "StudyDate": "20230615",
}


@dataclass
class Geometry:
    spacing: tuple[float, float, float]  # x, y, z (mm)
    origin: tuple[float, float, float]  # x, y, z (mm)
    direction: np.ndarray = field(default_factory=lambda: np.eye(3))  # columns = axis directions (ITK)

    def index_to_world(self, ijk_xyz: np.ndarray) -> np.ndarray:
        """ijk_xyz: (..., 3) continuous index (x, y, z) -> world LPS mm."""
        ijk = np.asarray(ijk_xyz, dtype=float) * np.asarray(self.spacing)
        return np.asarray(self.origin) + ijk @ np.asarray(self.direction).T


def rotation_direction(deg_about_z: float = 0.0, deg_about_x: float = 0.0, deg_about_y: float = 0.0) -> np.ndarray:
    def rot(a, axis):
        c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
        if axis == "x":
            return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
        if axis == "y":
            return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
        return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    return rot(deg_about_z, "z") @ rot(deg_about_x, "x") @ rot(deg_about_y, "y")


def make_head_phantom(shape_zyx=(96, 112, 96), spacing=(1.5, 1.5, 1.5), anisotropic=False, seed=0):
    """Return (volume_int16_HU, labels_uint8, Geometry).

    Labels: 0 air, 1 soft tissue (incl. brain-like interior), 2 skull-like shell, 3 mandible-like U with chin.
    With ``anisotropic=True`` the z spacing is doubled and the number of slices halved (same physical extent).
    """
    nz, ny, nx = (int(v) for v in shape_zyx)
    sx, sy, sz = (float(v) for v in spacing)
    if anisotropic:
        sz, nz = sz * 2.0, max(8, nz // 2)
    center = np.array([2.5, -7.5, 40.0])
    direction = np.eye(3)
    extent = np.array([(nx - 1) * sx, (ny - 1) * sy, (nz - 1) * sz])
    origin = center - extent / 2.0
    geom = Geometry((sx, sy, sz), tuple(origin), direction)
    zz, yy, xx = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij")
    X = origin[0] + xx * sx - center[0]
    Y = origin[1] + yy * sy - center[1]
    Z = origin[2] + zz * sz - center[2]
    rx, ry, rz = 62.0, 76.0, 66.0  # head semi-axes (mm)
    r2 = (X / rx) ** 2 + (Y / ry) ** 2 + (Z / rz) ** 2
    labels = np.zeros((nz, ny, nx), dtype=np.uint8)
    head = r2 <= 1.0
    labels[head] = 1
    # skull-like shell (calvaria), above the 'face' cut
    shell = (r2 >= 0.72**2) & (r2 <= 0.84**2) & (Z > -0.2 * rz)
    labels[shell & head] = 2
    # mandible-like U (opens posteriorly) with chin protrusion at anterior-inferior region
    mz1, mz0 = -0.40 * rz, -0.40 * rz - 26.0
    Rx, Ry = 0.55 * rx, 0.60 * ry
    u, v = X / Rx, Y / Ry
    rho = np.sqrt(u**2 + v**2)
    ring = (rho >= 0.80) & (rho <= 1.0) & (v < 0.35) & (Z >= mz0) & (Z <= mz1)
    chin = (((X) / 9.0) ** 2 + ((Y + Ry + 1.0) / 8.0) ** 2 + ((Z - (mz0 + 6.0)) / 11.0) ** 2) <= 1.0
    mand = (ring | chin) & head
    labels[mand] = 3
    # nasal air cavity (enclosed)
    cav = ((X / 6.0) ** 2 + ((Y + 0.72 * ry) / 10.0) ** 2 + ((Z + 0.22 * rz) / 12.0) ** 2) <= 1.0
    labels[cav & (labels == 1)] = 0
    rng = np.random.default_rng(seed)
    vol = np.full(labels.shape, -1000.0)
    vol[labels == 1] = 40.0
    vol[labels == 2] = 1200.0
    vol[labels == 3] = 1250.0
    noise_sd = np.select([labels == 0, labels == 1], [4.0, 6.0], default=40.0)
    vol += rng.standard_normal(vol.shape) * noise_sd
    return np.round(vol).astype(np.int16), labels, geom


# ---------------------------------------------------------------------------- volume writers


def to_sitk(array: np.ndarray, geometry: Geometry) -> sitk.Image:
    img = sitk.GetImageFromArray(np.ascontiguousarray(array))
    img.SetSpacing(tuple(float(s) for s in geometry.spacing))
    img.SetOrigin(tuple(float(s) for s in geometry.origin))
    img.SetDirection(tuple(float(s) for s in np.asarray(geometry.direction).reshape(-1)))
    return img


SYNTHETIC_NIFTI_DESCRIP = "FDT SYNTHETIC PHANTOM"  # NIfTI header ``descrip``: ingestion flags the file as synthetic


def write_nifti(volume, geometry: Geometry, path) -> Path:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    img = to_sitk(volume, geometry)
    img.SetMetaData("ITK_FileNotes", SYNTHETIC_NIFTI_DESCRIP)  # written to the NIfTI ``descrip`` field
    sitk.WriteImage(img, str(path))
    return Path(path)


def write_nrrd(volume, geometry: Geometry, path) -> Path:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sitk.WriteImage(to_sitk(volume, geometry), str(path))
    return Path(path)


def write_mha(volume, geometry: Geometry, path, compress: bool = False) -> Path:
    """Writes .mha (single file) or .mhd (+ .raw / .zraw if compress) depending on the extension."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sitk.WriteImage(to_sitk(volume, geometry), str(path), useCompression=compress)
    return Path(path)


def write_dicom_series(volume, geometry: Geometry, out_dir, modality="CT", series_uid=None, study_uid=None,
                       for_uid=None, series_description="SYNTHETIC PHANTOM", series_number=1, prefix="slice",
                       phi: Optional[dict] = None) -> list[Path]:
    """Write a valid single-frame CT/MR DICOM series (explicit VR LE, unsigned storage with RescaleIntercept)
    with FAKE PHI. ``modality`` may be "CT", "MR" or "CBCT" (written as Modality=CT with CBCT-typical
    manufacturer/model strings)."""
    import pydicom
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, generate_uid

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    nz, rows, cols = volume.shape
    series_uid = series_uid or generate_uid()
    study_uid = study_uid or generate_uid()
    for_uid = for_uid or generate_uid()
    is_mr = modality.upper() == "MR"
    sop_class = "1.2.840.10008.5.1.4.1.1.4" if is_mr else "1.2.840.10008.5.1.4.1.1.2"
    d = np.asarray(geometry.direction)
    iop = list(map(float, np.concatenate([d[:, 0], d[:, 1]])))
    intercept = -1024 if not is_mr else 0
    stored = np.clip(volume.astype(np.int64) - intercept, 0, 65535).astype("<u2")
    phi = {**FAKE_PHI, **(phi or {})}
    paths = []
    for k in range(nz):
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = sop_class
        sop_uid = generate_uid()
        meta.MediaStorageSOPInstanceUID = sop_uid
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        meta.ImplementationClassUID = generate_uid()
        p = out / f"{prefix}_{k:04d}.dcm"
        ds = FileDataset(str(p), {}, file_meta=meta, preamble=b"\0" * 128)
        ds.SOPClassUID, ds.SOPInstanceUID = sop_class, sop_uid
        for kk, vv in phi.items():
            setattr(ds, kk, vv)
        ds.PatientSex = "F"
        ds.StudyInstanceUID, ds.SeriesInstanceUID, ds.FrameOfReferenceUID = study_uid, series_uid, for_uid
        ds.Modality = "MR" if is_mr else "CT"
        if modality.upper() == "CBCT":
            ds.Manufacturer, ds.ManufacturerModelName = "Planmeca", "ProMax 3D CBCT (synthetic)"
            ds.KVP = "90"
        else:
            ds.Manufacturer, ds.ManufacturerModelName = ("FakeMed MR" if is_mr else "FakeMed CT"), "Phantom-1"
            ds.KVP = None if is_mr else "120"
        ds.SeriesDescription = series_description
        ds.SeriesNumber, ds.InstanceNumber, ds.AcquisitionNumber = series_number, k + 1, 1
        ds.ImageType = ["ORIGINAL", "PRIMARY", "AXIAL"]
        ds.ConvolutionKernel = "H30s" if not is_mr else None
        ds.SliceThickness = float(geometry.spacing[2])
        ds.PixelSpacing = [float(geometry.spacing[1]), float(geometry.spacing[0])]  # [row, col]
        ipp = np.asarray(geometry.origin) + k * geometry.spacing[2] * d[:, 2]
        ds.ImagePositionPatient = [float(x) for x in ipp]
        ds.ImageOrientationPatient = iop
        ds.SliceLocation = float(ipp @ d[:, 2])
        ds.Rows, ds.Columns = int(rows), int(cols)
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "MONOCHROME2"
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 16, 15, 0
        ds.RescaleIntercept, ds.RescaleSlope = float(intercept), 1.0
        ds.RescaleType = "HU" if not is_mr else "US"
        ds.StudyDate = phi["StudyDate"]
        ds.PixelData = stored[k].tobytes()
        ds["PixelData"].VR = "OW"
        ds.save_as(str(p), enforce_file_format=True) if _has_enforce() else ds.save_as(str(p), write_like_original=False)
        paths.append(p)
    return paths


def _has_enforce() -> bool:
    import inspect
    import pydicom.dataset as d
    return "enforce_file_format" in inspect.signature(d.Dataset.save_as).parameters


def write_dicom_seg(labels, geometry: Geometry, source_files: Sequence, out_path, label_names: dict[int, str]) -> Path:
    """Create a DICOM Segmentation with highdicom from a label volume aligned with ``source_files`` (sorted
    along +z, one file per slice)."""
    import highdicom as hd
    import pydicom
    from highdicom.seg import SegmentationTypeValues
    from highdicom.sr.coding import CodedConcept

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    srcs = [pydicom.dcmread(str(f)) for f in source_files]
    ids = sorted(int(i) for i in label_names)
    descs = []
    for n, lid in enumerate(ids, start=1):
        descs.append(hd.seg.SegmentDescription(
            segment_number=n, segment_label=label_names[lid],
            segmented_property_category=CodedConcept("85756007", "SCT", "Tissue"),
            segmented_property_type=CodedConcept("85756007", "SCT", "Tissue"),
            algorithm_type=hd.seg.SegmentAlgorithmTypeValues.MANUAL))
    pix = np.zeros(labels.shape, dtype=np.uint8)
    for n, lid in enumerate(ids, start=1):
        pix[labels == lid] = n
    seg = hd.seg.Segmentation(
        source_images=srcs, pixel_array=pix, segmentation_type=SegmentationTypeValues.BINARY,
        segment_descriptions=descs, series_instance_uid=hd.UID(), series_number=99, sop_instance_uid=hd.UID(),
        instance_number=1, manufacturer="FakeMed", manufacturer_model_name="SynthSeg", software_versions="0",
        device_serial_number="0")
    seg.save_as(str(out_path))
    return Path(out_path)


# ---------------------------------------------------------------------------- meshes


def make_icosphere(radius: float = 1.0, subdivisions: int = 2, center=(0.0, 0.0, 0.0)):
    import trimesh

    m = trimesh.creation.icosphere(subdivisions=subdivisions, radius=radius)
    return np.asarray(m.vertices) + np.asarray(center, dtype=float), np.asarray(m.faces, dtype=np.int64)


def write_mesh(vertices, faces, path, point_data: Optional[dict] = None) -> Path:
    """Write a triangle mesh; format chosen by extension (.stl .obj .ply .glb .vtk .vtu .msh)."""
    import trimesh

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix.lower()
    if ext in (".stl", ".obj", ".ply", ".glb", ".gltf"):
        m = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
        m.export(str(path))
    elif ext in (".vtk", ".vtu", ".msh"):
        import meshio

        meshio.write(str(path), meshio.Mesh(np.asarray(vertices), [("triangle", np.asarray(faces))],
                                            point_data=point_data or {}), file_format={".vtk": "vtk", ".vtu": "vtu", ".msh": "gmsh"}[ext])
    else:
        raise ValueError(ext)
    return path


def write_vtp(vertices, faces, path, mode: str = "ascii", point_data: Optional[dict] = None) -> Path:
    """Write VTK XML PolyData (.vtp): mode 'ascii', 'binary' (base64, uncompressed) or 'zlib'."""
    import base64
    import zlib

    v = np.asarray(vertices, dtype="<f8")
    f = np.asarray(faces, dtype="<i8")

    def arr(name, a, ncomp=1):
        a = np.ascontiguousarray(a)
        tname = {"float64": "Float64", "int64": "Int64", "float32": "Float32"}[a.dtype.name]
        att = f'type="{tname}" Name="{name}" NumberOfComponents="{ncomp}"'
        if mode == "ascii":
            body = " ".join(repr(x) for x in a.ravel().tolist())
            return f'<DataArray {att} format="ascii">{body}</DataArray>'
        raw = a.tobytes()
        if mode == "binary":
            body = base64.b64encode(np.uint32(len(raw)).tobytes() + raw).decode()
        else:
            comp = zlib.compress(raw)
            hdr = np.array([1, len(raw), len(raw), len(comp)], dtype="<u4").tobytes()
            body = base64.b64encode(hdr).decode() + base64.b64encode(comp).decode()
        return f'<DataArray {att} format="binary">{body}</DataArray>'

    comp_attr = ' compressor="vtkZLibDataCompressor"' if mode == "zlib" else ""
    pd = ""
    for k, a in (point_data or {}).items():
        pd += arr(k, np.asarray(a, dtype="<f8"))
    xml = (f'<?xml version="1.0"?><VTKFile type="PolyData" version="1.0" byte_order="LittleEndian" '
           f'header_type="UInt32"{comp_attr}><PolyData><Piece NumberOfPoints="{len(v)}" NumberOfVerts="0" '
           f'NumberOfLines="0" NumberOfStrips="0" NumberOfPolys="{len(f)}"><PointData>{pd}</PointData><CellData/>'
           f'<Points>{arr("Points", v, 3)}</Points><Polys>{arr("connectivity", f.ravel())}'
           f'{arr("offsets", np.arange(3, 3 * len(f) + 1, 3, dtype="<i8"))}</Polys></Piece></PolyData></VTKFile>')
    Path(path).write_text(xml)
    return Path(path)


def write_glb_scene(geoms: dict, path) -> Path:
    """geoms: name -> (vertices, faces). One node per named geometry."""
    import trimesh

    sc = trimesh.Scene()
    for name, (v, f) in geoms.items():
        sc.add_geometry(trimesh.Trimesh(vertices=v, faces=f, process=False), node_name=name, geom_name=name)
    sc.export(str(path))
    return Path(path)


def make_tet_cube(size: float = 10.0, n: int = 2):
    """Structured tetrahedral mesh of a cube (6 tets per cell)."""
    g = np.linspace(0, size, n + 1)
    pts = np.array([[x, y, z] for z in g for y in g for x in g])
    idx = lambda i, j, k: i + (n + 1) * (j + (n + 1) * k)
    tets = []
    for k in range(n):
        for j in range(n):
            for i in range(n):
                c = [idx(i, j, k), idx(i + 1, j, k), idx(i + 1, j + 1, k), idx(i, j + 1, k),
                     idx(i, j, k + 1), idx(i + 1, j, k + 1), idx(i + 1, j + 1, k + 1), idx(i, j + 1, k + 1)]
                for t in ((0, 1, 2, 6), (0, 2, 3, 6), (0, 3, 7, 6), (0, 7, 4, 6), (0, 4, 5, 6), (0, 5, 1, 6)):  # Kuhn, conforming
                    tets.append([c[a] for a in t])
    return pts, np.array(tets, dtype=np.int64)


def write_tet_mesh(nodes, tets, path, cell_data: Optional[dict] = None) -> Path:
    import meshio

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ft = {".vtk": "vtk", ".vtu": "vtu", ".msh": "gmsh"}[path.suffix.lower()]
    cd = {k: [np.asarray(v)] for k, v in (cell_data or {}).items()}
    meshio.write(str(path), meshio.Mesh(np.asarray(nodes), [("tetra", np.asarray(tets))], cell_data=cd), file_format=ft)
    return path
