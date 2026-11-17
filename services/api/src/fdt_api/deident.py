"""DICOM de-identification (basic-profile *style*, NOT a certified PS3.15 implementation) and the de-identified export.

What is done to every DICOM instance (see ``DEIDENTIFICATION.md`` generated into each export):
  * direct identifiers listed in ``REMOVE`` are deleted, ``DUMMY`` ones are replaced by a constant, dates/times removed;
  * ALL private tags, overlay groups (60xx) and curve groups (50xx) are deleted;
  * every UID (VR UI) except SOP-class/transfer-syntax/implementation-class ones is remapped with HMAC-SHA256 under a
    random per-export key (consistent inside the export, not reversible, not linkable across exports);
  * the instance is REFUSED (whole export aborts) if BurnedInAnnotation == YES, or if it is absent/unknown for image
    types that commonly carry burned-in text (secondary capture, screen save, US/XA/CR/DX/MG... modalities).
Pixel data are not modified: burned-in text that is not flagged cannot be detected, and the facial surface itself
is identifying (see residual risks).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import zipfile
from pathlib import Path
from typing import Iterable, Optional

import pydicom
from pydicom.datadict import tag_for_keyword
from pydicom.dataset import Dataset

REMOVE = """AcquisitionComments AcquisitionDate AcquisitionDateTime AcquisitionTime AdditionalPatientHistory AdmissionID
AdmittingDiagnosesDescription ConsultingPhysicianName ContentDate ContentTime ContributionDescription CountryOfResidence
CurrentPatientLocation DerivationDescription DeviceSerialNumber DischargeDiagnosisDescription EthnicGroup FrameComments
GantryID DetectorID ImageComments InstanceCreationDate InstanceCreationTime InstitutionAddress InstitutionName
InstitutionalDepartmentName IssuerOfPatientID LastMenstrualDate MedicalAlerts MilitaryRank NameOfPhysiciansReadingStudy
Occupation OperatorsName OtherPatientIDs OtherPatientIDsSequence OtherPatientNames PatientAddress PatientAge
PatientBirthName PatientBirthTime PatientComments PatientInsurancePlanCodeSequence PatientMotherBirthName PatientReligiousPreference
PatientSexNeutered PatientSize PatientState PatientTelephoneNumbers PatientWeight PerformedProcedureStepDescription
PerformedProcedureStepID PerformedProcedureStepStartDate PerformedProcedureStepStartTime PerformingPhysicianName
PhysiciansOfRecord PhysiciansReadingStudy PregnancyStatus ProtocolName RegionOfResidence ReferringPhysicianAddress
ReferringPhysicianTelephoneNumbers RequestAttributesSequence RequestedProcedureDescription RequestedProcedureID
RequestingPhysician ResponsiblePerson ScheduledPerformingPhysicianName ScheduledProcedureStepDescription SeriesDate SeriesDescription
SeriesTime SmokingStatus StationName StudyDate StudyDescription StudyTime TimezoneOffsetFromUTC PlateID CassetteID
ReferencedPatientSequence ReferencedStudySequence ReferencedImageSequence ClinicalTrialSponsorName ClinicalTrialProtocolID
ClinicalTrialSiteName ClinicalTrialSubjectID ClinicalTrialSubjectReadingID PatientBirthDate PatientSex AccessionNumber
ReferringPhysicianName StudyID PatientID PatientName""".split()
KEEP_UIDS = {"SOPClassUID", "TransferSyntaxUID", "MediaStorageSOPClassUID", "ImplementationClassUID", "CodingSchemeUID"}
DUMMY = {"PatientName": "ANONYMOUS", "PatientID": "ANON", "StudyID": "1", "AccessionNumber": ""}
_REMOVE_TAGS = {tag_for_keyword(k) for k in REMOVE if tag_for_keyword(k) is not None}
RISKY_MODALITIES = {"SC", "OT", "US", "XA", "RF", "CR", "DX", "MG", "IO", "PX", "XC", "ES", "SM", "OP", "OPT", "OPM"}
SC_SOP_PREFIX = "1.2.840.10008.5.1.4.1.1.7"


class DeidentificationRefused(Exception):
    pass


class UidMapper:
    def __init__(self):
        self._key = os.urandom(32)
        self.map: dict[str, str] = {}

    def __call__(self, uid: str) -> str:
        if uid not in self.map:
            h = hmac.new(self._key, uid.encode(), hashlib.sha256).digest()
            self.map[uid] = "2.25." + str(int.from_bytes(h[:16], "big"))
        return self.map[uid]


def burned_in_risk(ds: Dataset) -> Optional[str]:
    bia = str(ds.get("BurnedInAnnotation", "")).strip().upper()
    if bia == "YES":
        return "BurnedInAnnotation=YES"
    image_type = [str(x).upper() for x in (ds.get("ImageType") or [])]
    mod = str(ds.get("Modality", "")).strip().upper()
    sop = str(ds.get("SOPClassUID", ""))
    risky = "SECONDARY" in image_type or "SCREEN SAVE" in image_type or sop.startswith(SC_SOP_PREFIX) or mod in RISKY_MODALITIES
    if bia != "NO" and risky:
        it = "/".join(image_type) or "?"
        return (f"BurnedInAnnotation is absent/unknown for an image type likely to carry burned-in text "
                f"(modality={mod or '?'}, ImageType={it})")
    return None


def _walk(ds: Dataset, uid: UidMapper) -> None:
    for tag in [t for t in list(ds.keys()) if t in _REMOVE_TAGS or t.group in range(0x5000, 0x5100, 2) or
                (0x6000 <= t.group <= 0x60FF and t.group % 2 == 0) or t.is_private]:
        kw = pydicom.datadict.keyword_for_tag(tag)
        if kw in DUMMY:
            ds[tag].value = DUMMY[kw]
        else:
            del ds[tag]
    for elem in ds:
        if elem.VR == "UI" and pydicom.datadict.keyword_for_tag(elem.tag) not in KEEP_UIDS and elem.value:
            if elem.VM > 1:
                elem.value = [uid(str(v)) for v in elem.value]
            else:
                elem.value = uid(str(elem.value))
        elif elem.VR == "SQ":
            for item in elem.value:
                _walk(item, uid)


def deidentify_dataset(ds: Dataset, uid: UidMapper) -> None:
    risk = burned_in_risk(ds)
    if risk:
        raise DeidentificationRefused(risk)
    _walk(ds, uid)
    for kw, v in DUMMY.items():  # top level only: the dummy identifiers always exist, as constants
        setattr(ds, kw, v)
    if hasattr(ds, "file_meta") and ds.file_meta is not None and "MediaStorageSOPInstanceUID" in ds.file_meta:
        ds.file_meta.MediaStorageSOPInstanceUID = uid(str(ds.file_meta.MediaStorageSOPInstanceUID))
    ds.PatientIdentityRemoved = "YES"
    ds.DeidentificationMethod = "FDT basic-profile-style (NOT certified PS3.15 E.1)"
    ds.LongitudinalTemporalInformationModified = "REMOVED"


def iter_dicom_files(root: Path) -> Iterable[Path]:
    for p in sorted(root.rglob("*")):
        if p.is_file():
            yield p


def deidentify_originals(src_files: list[tuple[str, Path]], out_dir: Path, scratch: Path) -> dict:
    """``src_files``: [(uploaded relpath, decrypted plaintext path)] (zip archives are expanded). Writes de-identified
    DICOM to ``out_dir`` with sequential PHI-free names. Raises DeidentificationRefused. Returns a report dict."""
    uid = UidMapper()
    out_dir.mkdir(parents=True, exist_ok=True)
    candidates: list[Path] = []
    skipped = 0
    for i, (rel, path) in enumerate(src_files):
        if rel.lower().endswith(".zip"):
            ex = scratch / f"zip-{i}"
            ex.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(path) as z:
                if len(z.namelist()) > 200000:
                    raise DeidentificationRefused("archive has too many members")
                for n, info in enumerate(z.infolist()):
                    if info.is_dir():
                        continue
                    with z.open(info) as fi, open(ex / f"m{n:06d}", "wb") as fo:
                        for chunk in iter(lambda: fi.read(1 << 20), b""):
                            fo.write(chunk)
            candidates.extend(iter_dicom_files(ex))
        else:
            candidates.append(path)
    series_idx: dict[str, int] = {}
    counts: dict[int, int] = {}
    n_ok = 0
    for p in candidates:
        try:
            ds = pydicom.dcmread(str(p), force=False)
            if "SOPClassUID" not in ds and "Modality" not in ds:
                raise ValueError("not an image object")
        except Exception:
            skipped += 1
            continue
        deidentify_dataset(ds, uid)
        s = str(ds.get("SeriesInstanceUID", "0"))
        k = series_idx.setdefault(s, len(series_idx) + 1)
        counts[k] = counts.get(k, 0) + 1
        d = out_dir / f"series-{k:03d}"
        d.mkdir(exist_ok=True)
        ds.save_as(str(d / f"IM-{counts[k]:06d}.dcm"))
        n_ok += 1
    if n_ok == 0:
        raise DeidentificationRefused("no DICOM instances could be read among the originals (only DICOM originals can be de-identified)")
    return {"instances": n_ok, "series": len(series_idx), "skipped_non_dicom_files": skipped, "uids_remapped": len(uid.map)}


DEID_MD = """# De-identification record

Generated by the FDT platform for one study export. **Read the residual risks before sharing this archive.**

## What this archive contains
{contents}

## What was removed or changed
### Manifest and summaries (always)
- Original **file names** and archive member lists (replaced by `source-<n>` labels and counts).
- Source `metadata` dictionaries (DICOM header fields etc.): only an allow-list of acquisition-technique fields is kept: `{keep}`.
- File names quoted inside warnings / QC messages are replaced by the source label.
- Owner / user names, sharing information, job logs, audit records and the study's internal storage names are not exported.
- `study_id`, layer ids and simulation ids are random UUIDs generated by the platform (kept so that the files cross-reference).
- The `created_at` timestamp is the *upload* time to this platform (not an examination date) and is kept.
- The SHA-256 digests of the originals are kept (provenance); they are digests of the identifiable originals.
{dicom_section}

## Residual risks (not removed, cannot be removed)
1. **The facial surface is identifying.** The skin layer (and the soft-tissue label volume) of a face reconstructed from CT/CBCT/MR is a
   3D likeness of the person: biometric data. It can be re-identified by face recognition on a rendering, or matched to photographs.
   It **cannot be de-identified without destroying the purpose of the data**. Treat this export as personal (health + biometric) data;
   de-identification here means "direct identifiers removed", NOT anonymisation in the legal sense.
2. Skeletal geometry, dental work, implants and anatomical variants are individually distinctive.
3. Acquisition parameters, voxel geometry, rare findings and the upload time can contribute to re-identification in small cohorts.
4. Burned-in text in pixel data can only be refused when flagged (BurnedInAnnotation / image type); unflagged burned-in text is not detected.
5. This is a basic-profile-*style* pass (PS3.15 Annex E, Basic Application Level Confidentiality Profile), NOT a certified or validated
   implementation; no clean-descriptors / retain-longitudinal options are applied. Free-text fields not in the list below may still hold PHI.
6. A formal re-identification risk assessment and legal basis for any onward transfer remain the operator's responsibility.

## DICOM attributes removed or blanked (keywords)
{removed}

Also removed: all private attributes, overlay groups (60xx), curve groups (50xx). All UIDs except SOP Class / Transfer Syntax /
Implementation Class were remapped with HMAC-SHA256 under a random per-export key (consistent within this archive, not reversible).
PatientName/PatientID/StudyID were replaced by constants; `PatientIdentityRemoved=YES` and `DeidentificationMethod` were set.
"""


def deid_markdown(contents: list[str], keep: list[str], dicom_report: Optional[dict]) -> str:
    if dicom_report is None:
        dsec = ("\n### DICOM originals\nNot included (default). Originals are excluded from exports unless explicitly requested.")
    else:
        dsec = (f"\n### DICOM originals (included on request)\n{dicom_report['instances']} instance(s) in {dicom_report['series']} series; "
                f"{dicom_report['uids_remapped']} UID(s) remapped; {dicom_report['skipped_non_dicom_files']} non-DICOM file(s) skipped "
                "(other formats cannot be de-identified by this pass and are NOT included).")
    return DEID_MD.format(contents="\n".join(f"- {c}" for c in contents), keep=", ".join(keep), dicom_section=dsec,
                          removed=", ".join(sorted(set(REMOVE))))
