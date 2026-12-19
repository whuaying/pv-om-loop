"""Dataset registry, license-aware importers and normalized evidence replay.

Raw third-party data is always supplied or downloaded outside the repository.
Only manifests and derived evaluation summaries are designed to be shareable.
"""
from __future__ import annotations

import sys
import csv
import hashlib
import io
import itertools
import json
import math
import os
import posixpath
import re
import shutil
import statistics
import tempfile
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
REGISTRY_PATH = ROOT / "backend" / "fixtures" / "evidence_dataset_registry.json"
DATA_ROOT = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT) / "data"
DEFAULT_RAW_ROOT = DATA_ROOT / "evidence-datasets"
NORMALIZED_ROOT = DATA_ROOT / "normalized-evidence"
MAX_DOWNLOAD_BYTES = 2_000_000_000
MAX_ROWS = 2_000_000
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stable_id(*parts) -> str:
    text = "\x1f".join(str(p) for p in parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_registry(path=REGISTRY_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def list_sources(path=REGISTRY_PATH):
    return [dict(item) for item in _read_registry(path)["datasets"]]


def _dataset(dataset_id, registry_path=REGISTRY_PATH):
    row = next((x for x in list_sources(registry_path) if x["id"] == dataset_id), None)
    if row is None:
        raise ValueError(f"unknown dataset: {dataset_id}")
    return row


def _safe_children(root: Path, pattern: str):
    """Resolve a glob and reject traversal/symlink escapes from a supplied root."""
    root = root.resolve()
    matches = []
    for path in root.glob(pattern):
        resolved = path.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError("dataset path escapes supplied root") from exc
        if resolved.is_file():
            matches.append(resolved)
    return sorted(matches)


def _download(url, target: Path, *, max_bytes=MAX_DOWNLOAD_BYTES):
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "pv-om-evidence-ingestor/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        length = response.headers.get("Content-Length")
        if length and int(length) > max_bytes:
            raise ValueError("download exceeds configured size limit")
        written = 0
        with target.open("wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise ValueError("download exceeds configured size limit")
                out.write(chunk)
    return target


def prepare_raw(dataset_id, *, raw_root=DEFAULT_RAW_ROOT, source_path=None, download=False,
                accepted_license=None, registry_path=REGISTRY_PATH):
    """Place raw data in ignored storage and write its provenance manifest.

    NC/SA data and unknown-license sources require a caller-supplied local copy
    and explicit license acknowledgement. This function never ships raw data.
    """
    item = _dataset(dataset_id, registry_path)
    license_id = str(item.get("license", "unknown")).upper()
    restricted = license_id == "CC-BY-NC-SA-2.0" or license_id.startswith("CC-BY-NC-SA")
    unknown = license_id in ("UNKNOWN", "NOASSERTION", "")
    if download and (restricted or unknown or not item.get("download_url")):
        raise ValueError("automatic download disabled for restricted/unknown or unavailable sources")
    if restricted and accepted_license != license_id:
        raise ValueError(f"explicit license acknowledgement required: {license_id}")
    if unknown and accepted_license != "I_HAVE_RIGHTS_TO_USE_THIS_DATASET":
        raise ValueError("explicit rights acknowledgement required for unknown-license dataset")
    root = Path(raw_root).resolve() / dataset_id
    root.mkdir(parents=True, exist_ok=True)
    if download:
        filename = item.get("archive_name") or item.get("file_name")
        if not filename:
            raise ValueError("registry entry lacks a deterministic archive name")
        raw_path = _download(item["download_url"], root / filename)
    elif source_path:
        src = Path(source_path).expanduser().resolve()
        if not src.exists():
            raise ValueError(f"source path does not exist: {src}")
        if src.is_dir():
            raw_path = src
        else:
            raw_path = root / src.name
            if src != raw_path.resolve():
                shutil.copy2(src, raw_path)
    else:
        raise ValueError("provide --source or --download")
    files = []
    if raw_path.is_file():
        files = [{"path": str(raw_path), "size_bytes": raw_path.stat().st_size,
                  "sha256": _sha256_file(raw_path)}]
    else:
        for f in sorted(raw_path.rglob("*")):
            if f.is_file():
                try:
                    f.resolve().relative_to(raw_path.resolve())
                except ValueError as exc:
                    raise ValueError("dataset directory contains a symlink escape") from exc
                files.append({"path": str(f), "size_bytes": f.stat().st_size,
                              "sha256": _sha256_file(f)})
    manifest = {"schema_version": 1, "dataset_id": dataset_id,
                "title": item["title"], "license": item["license"],
                "source_url": item["source_url"], "raw_location": str(raw_path),
                "downloaded_by_tool": bool(download), "license_acknowledgement": accepted_license,
                "files": files, "raw_is_lfs_pointer_warning": False}
    if raw_path.is_file():
        with raw_path.open("rb") as f:
            manifest["raw_is_lfs_pointer_warning"] = f.read(256).startswith(LFS_POINTER)
    manifest_path = root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def _walk_raw(dataset, raw_root, source_path=None):
    root = Path(source_path).expanduser().resolve() if source_path else Path(raw_root).resolve() / dataset["id"]
    if not root.exists():
        raise ValueError(f"raw data not found: {root}; run prepare first")
    if root.is_file():
        return [root]
    return [p for p in root.rglob("*") if p.is_file() and "manifest.json" not in p.name]


def _base_sample(dataset_id, rel, source_hash, *, sample_type, label=None, group=None,
                 modality=None, asset_granularity=None):
    return {"sample_id": _stable_id(dataset_id, rel), "dataset_id": dataset_id,
            "sample_type": sample_type, "label": label, "group_id": str(group or rel),
            "modality": modality, "asset_granularity": asset_granularity,
            "source_relative_path": rel, "source_file_sha256": source_hash,
            "source_measurement_id": None, "timestamp": None,
            "evidence_scope": "benchmark_only", "origin": "external_dataset",
            "simulation_only": False}


def _root_label(dataset_id, label):
    value = re.sub(r"[^a-z0-9]+", " ", str(label or "").casefold()).strip()
    if dataset_id == "raptor_infrared":
        if "soil" in value or "dirt" in value:
            return "soiling_or_surface_debris"
        if "shadow" in value or "vegetation" in value:
            return "shading_or_occlusion"
        if "diode" in value or "offline" in value:
            return "electrical_or_bypass_diode"
        if "crack" in value or "hot spot" in value:
            return "thermal_or_module_defect"
    elif dataset_id == "dm_pv":
        if any(word in value for word in ("bird", "weed", "reflection")):
            return "surface_occlusion_or_reflection"
        if "diode" in value:
            return "electrical_or_bypass_diode"
        if "hotspot" in value or "hot spot" in value:
            return "thermal_or_module_defect"
    elif dataset_id == "tecnalia_fdd":
        if any(word in value for word in ("corrosion", "ribbon", "crack", "yellow", "resistance")):
            return "electrical_or_module_degradation"
    elif dataset_id == "reunion_shading" and value not in ("", "0", "normal", "healthy", "none"):
        return "shading_or_occlusion"
    return "normal" if value in ("", "0", "normal", "healthy", "no anomaly", "none") else "unknown_or_dataset_specific"


def _group_bucket(sample):
    props = sample.get("properties", {})
    stamp = sample.get("timestamp")
    if stamp:
        try:
            parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            return parsed.replace(minute=0, second=0, microsecond=0).isoformat()
        except ValueError:
            return str(stamp)[:13]
    return str(props.get("snapshot_id") or props.get("batch") or props.get("day") or "all")


def _adapt_raptor(dataset, files):
    archive = next((p for p in files if p.suffix.lower() == ".zip"), None)
    if archive is None:
        raise ValueError("Raptor Maps dataset expects its original ZIP archive")
    if archive.stat().st_size > 2_000_000_000:
        raise ValueError("Raptor Maps archive exceeds safe ingestion limit")
    count = 0
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        relative_index = {}
        normalized_names = {posixpath.normpath(name.replace("\\", "/")): name for name in names}
        for normalized, original in normalized_names.items():
            parts = normalized.split("/")
            relative_index.setdefault("/".join(parts[-2:]), []).append(original)
        meta_candidates = [original for key, originals in relative_index.items()
                           if posixpath.basename(key) == "module_metadata.json" for original in originals]
        meta_name = meta_candidates[0] if len(meta_candidates) == 1 else None
        if not meta_name:
            raise ValueError("module_metadata.json is missing from the archive")
        metadata = json.loads(zf.read(meta_name))
        for image_no, entry in metadata.items():
            rel = posixpath.normpath(str(entry.get("image_filepath", "")).replace("\\", "/"))
            if not rel or rel in (".", "..") or rel.startswith("../"):
                continue
            parts = rel.split("/")
            key = "/".join(parts[-2:])
            candidates = relative_index.get(key, [])
            if len(candidates) != 1:
                continue
            match = candidates[0]
            info = zf.getinfo(match)
            if info.file_size > 5_000_000:
                continue
            payload = zf.read(match)
            if payload.startswith(LFS_POINTER):
                continue
            label = str(entry.get("anomaly_class", "unknown"))
            sample = _base_sample(dataset["id"], rel, hashlib.sha256(payload).hexdigest(),
                                  sample_type="image_classification", label=label,
                                  group=str(image_no), modality="thermal_rgb_render",
                                  asset_granularity="module_crop")
            sample["root_category"] = _root_label(dataset["id"], label)
            sample["properties"] = {"pixel_note": "24x40; display/ML crop, not radiometric temperature"}
            count += 1
            yield sample
    if not count:
        raise ValueError("archive yielded no usable samples")


def _adapt_directory_images(dataset, files):
    count = 0
    for path in files:
        if path.suffix.lower() not in IMAGE_EXTS:
            continue
        with path.open("rb") as stream:
            header = stream.read(4096)
        if header.startswith(LFS_POINTER):
            raise ValueError(f"Git LFS pointer is not image data: {path}")
        rel = path.name
        sample = _base_sample(dataset["id"], rel, _sha256_file(path),
                              sample_type="image_classification", label=None,
                              group=path.stem, modality=dataset.get("modality", "image"),
                              asset_granularity=dataset.get("asset_granularity", "cell_crop"))
        sample["properties"] = {"image_path": path.name}
        count += 1
        yield sample
    if not count:
        raise ValueError("no image samples found in supplied directory")


def _adapt_dm_pv(dataset, files):
    label_files = [p for p in files if p.name.lower() in ("annotations.csv", "labels.csv", "instances.csv")]
    if not label_files:
        raise ValueError("DM-PV needs the complete author annotation export; repository class list alone is insufficient")
    placeholders = [p for p in files if p.suffix.lower() in IMAGE_EXTS and p.read_bytes()[:256].startswith(LFS_POINTER)]
    if placeholders:
        raise ValueError(f"{len(placeholders)} Git LFS pointer(s), not image bytes; fetch the authorized LFS media first")
    count = 0
    for label_file in label_files:
        for row_no, row in _iter_csv_rows(label_file, delimiter=None):
            lower = {k.casefold(): k for k in row}
            filename_key = next((lower[k] for k in lower if k in ("filename", "file_name", "image", "image_path", "path")), None)
            label_key = next((lower[k] for k in lower if k in ("class", "class_name", "label", "category")), None)
            if not filename_key or not label_key:
                raise ValueError("DM-PV annotation CSV must contain filename and class/label columns")
            image_value = row[filename_key].replace("\\", "/")
            modality = "thermal" if "ir" in image_value.casefold() or "thermal" in image_value.casefold() else "visible_rgb"
            # Pairing is represented only when the supplied metadata declares a
            # common basename/ID. Never infer alignment from sort order.
            pair_key = next((row[lower[k]] for k in lower if k in ("pair_id", "frame_id", "image_id", "stem")), None)
            label = row[label_key].strip()
            sample = _base_sample(dataset["id"], image_value,
                                  _stable_id(label_file.name, row_no, row),
                                  sample_type="object_detection", label=label,
                                  group=pair_key or Path(image_value).stem, modality=modality,
                                  asset_granularity="module_or_array_bbox")
            image_path = (label_file.parent / image_value).resolve()
            try:
                image_path.relative_to(label_file.parent.resolve())
            except ValueError as exc:
                raise ValueError(f"DM-PV image path escapes dataset directory at row {row_no}") from exc
            sample["properties"] = {"annotation_row": row, "pair_id": pair_key,
                                    "annotation_file": label_file.name,
                                    "image_path": image_value}
            sample["root_category"] = _root_label(dataset["id"], label)
            count += 1
            yield sample
    if not count:
        raise ValueError("DM-PV annotation file contains no labeled objects")


def _iter_csv_rows(path, *, delimiter=","):
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        if delimiter is None:
            sample = stream.read(8192)
            stream.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            reader = csv.DictReader(stream, dialect=dialect)
        else:
            reader = csv.DictReader(stream, delimiter=delimiter)
        for index, row in enumerate(reader, 1):
            if index > MAX_ROWS:
                raise ValueError("CSV row limit exceeded")
            yield index + 1, row


def _column(row, aliases):
    """Case/punctuation-insensitive lookup for published CSV header variants."""
    def canonical(value):
        return re.sub(r"[^a-z0-9]+", "", str(value).casefold())
    by_name = {canonical(key): key for key in row}
    for alias in aliases:
        key = by_name.get(canonical(alias))
        if key is not None and row.get(key) not in (None, ""):
            return row[key]
    return None


def _number(value):
    if value is None:
        return None
    try:
        result = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _safe_ts(value):
    if not value:
        return None
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat()
    except ValueError:
        return text


def _adapt_deepsolareye(dataset, files):
    csvs = [p for p in files if p.suffix.lower() == ".csv"]
    archives = [p for p in files if p.suffix.lower() == ".zip"]
    extracted_root = None
    if not csvs and archives:
        archive = archives[0]
        extracted_root = tempfile.TemporaryDirectory(prefix="pvom-deepsolareye-")
        root = Path(extracted_root.name).resolve()
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                member = Path(info.filename)
                if member.is_absolute() or ".." in member.parts or info.file_size > 20_000_000:
                    continue
                target = (root / member).resolve()
                try:
                    target.relative_to(root)
                except ValueError:
                    continue
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
        csvs = list(root.rglob("*.csv"))
        if not csvs:
            extracted_root.cleanup()
            raise ValueError("DeepSolarEye archive has no CSV metadata; supply its extracted image/label tree")
    if not csvs:
        raise ValueError("DeepSolarEye importer expects extracted CSV metadata or the official ZIP archive")
    count = 0
    count = 0
    warnings = Counter()
    for csv_path in csvs:
        for row_no, row in _iter_csv_rows(csv_path, delimiter=None):
            image_value = _column(row, ("image", "filename", "file", "path", "image_path", "image_file"))
            if not image_value:
                # Some releases have no header and use image, power-loss,
                # irradiance, timestamp, reference-power columns in that order.
                values = list(row.values())
                if values and Path(str(values[0])).suffix.lower() in IMAGE_EXTS:
                    image_value = values[0]
            if not image_value:
                warnings["missing_image_field"] += 1
                continue
            image_path = (csv_path.parent / image_value).resolve()
            allowed_root = csv_path.parent.resolve()
            if not image_path.is_file() and extracted_root is not None:
                image_path = (Path(extracted_root.name) / image_value).resolve()
                allowed_root = Path(extracted_root.name).resolve()
            try:
                image_path.relative_to(allowed_root)
            except ValueError as exc:
                raise ValueError(f"CSV image path escapes dataset directory at row {row_no}") from exc
            if not image_path.is_file():
                warnings["missing_image_file"] += 1
                continue
            loss = _column(row, ("power_loss", "power_loss_fraction", "loss", "soiling_loss", "relative_loss"))
            loss_value = _number(loss)
            sample = _base_sample(dataset["id"], str(image_value), _sha256_file(image_path),
                                  sample_type="soiling_regression", label="soiling" if loss_value is not None else None,
                                  group=row.get("batch") or row.get("day") or row.get("timestamp") or row_no,
                                  modality="visible_rgb", asset_granularity="panel_frame")
            sample["properties"] = {"image_path": str(image_path), "power_loss_fraction": loss_value,
                                    "raw_fields": row}
            if warnings:
                sample["normalization_warning_counts_so_far"] = dict(warnings)
            count += 1
            yield sample
    if extracted_root is not None:
        extracted_root.cleanup()
    if not count:
        raise ValueError("DeepSolarEye metadata contained no usable image/label rows")


def _adapt_tecnalia(dataset, files):
    csvs = [p for p in files if p.suffix.lower() == ".csv"]
    if not csvs:
        raise ValueError("TECNALIA importer expects extracted CSV files")
    count = 0
    for path in csvs:
        for row_no, row in _iter_csv_rows(path, delimiter=None):
            timestamp = _safe_ts(_column(row, ("timestamp", "time", "datetime", "date_time", "fecha")))
            if timestamp is None:
                continue
            module_id = _column(row, ("module", "module_id", "device", "device_id", "module_name", "modulo")) or path.stem
            current = _number(_column(row, ("mpp_current", "mpp_current_a", "current_mpp", "imp", "i_mpp", "current_a", "i_mean", "i mean", "ipv")))
            voltage = _number(_column(row, ("mpp_voltage", "mpp_voltage_v", "voltage_mpp", "vmp", "v_mpp", "voltage_v", "v_mean", "v mean", "vpv")))
            power = _number(_column(row, ("mpp_power", "mpp_power_w", "p_mpp", "maximum_power", "power_w", "pmax", "p mppt")))
            irradiance = _number(_column(row, ("poa_irradiance_w_m2", "poa_irradiance", "poa", "irradiance", "irradiance_w_m2", "ghi", "g poa", "gpoa", "poa w m2")))
            temperature = _number(_column(row, ("module_temperature_c", "module_temperature", "module_temp", "temperature_module", "pv_temperature", "t module", "tmod", "module temperature")))
            fault_label = _column(row, ("failure_mode", "fault_mode", "fault_label", "failure", "fault", "degradation_mode", "failure description", "failure type"))
            if not any(value is not None for value in (current, voltage, power, irradiance, temperature)):
                continue
            sample = _base_sample(dataset["id"], f"{path.name}:{row_no}", _stable_id(path.name, row_no, row),
                                  sample_type="electrical_timeseries", label=fault_label or "unknown",
                                  group=module_id,
                                  modality="MPP_IV_environment", asset_granularity="module")
            sample["timestamp"] = timestamp
            sample["root_category"] = _root_label(dataset["id"], fault_label)
            sample["properties"] = {"current_a": current, "voltage_v": voltage, "power_w": power,
                                    "irradiance_w_m2": irradiance, "module_temp_c": temperature,
                                    "module_id": module_id, "fault_label": fault_label,
                                    "peer_median_a": None,
                                    "raw_fields": row, "column_mapping_status": "recognized"}
            count += 1
            yield sample
    if not count:
        raise ValueError("TECNALIA CSV fields unsupported or no mapped electrical/time rows found")


def _adapt_reunion(dataset, files):
    csvs = [p for p in files if p.suffix.lower() == ".csv"]
    if not csvs:
        raise ValueError("La Reunion importer expects local CSV files extracted from the Zenodo record")
    count = 0
    for path in csvs:
        for row_no, row in _iter_csv_rows(path, delimiter=";"):
            timestamp = _safe_ts(_column(row, ("timestamp", "time", "datetime", "date_time", "date")))
            if timestamp is None:
                continue
            module_id = _column(row, ("inverter", "inverter_id", "device", "device_id")) or path.stem
            dc_current = _number(_column(row, ("dc_current", "current_dc", "input_current", "i_dc", "dc_current_a")))
            dc_power = _number(_column(row, ("dc_power", "power_dc", "input_power", "p_dc", "dc_power_w")))
            ac_power = _number(_column(row, ("ac_power", "power_ac", "active_power", "p_ac", "ac_power_w")))
            irradiance = _number(_column(row, ("irradiance", "poa_irradiance", "solar_irradiance", "irradiance_w_m2", "ghi")))
            temperature = _number(_column(row, ("module_temperature", "pv_temperature", "module_temp", "temperature")))
            fault_key = _column(row, ("fault", "fault_type", "shade_fault", "shading", "fault_label", "state", "fault id", "fault code"))
            if not any(value is not None for value in (dc_current, dc_power, ac_power, irradiance)):
                continue
            label = str(fault_key or "unknown")
            sample = _base_sample(dataset["id"], f"{path.name}:{row_no}", _stable_id(path.name, row_no, row),
                                  sample_type="electrical_timeseries", label=label,
                                  group=module_id, modality="AC_DC_power_weather", asset_granularity="plant_inverter")
            sample["timestamp"] = timestamp
            sample["root_category"] = _root_label(dataset["id"], label)
            sample["properties"] = {"current_a": dc_current, "power_dc_w": dc_power,
                                    "power_ac_w": ac_power, "irradiance_w_m2": irradiance,
                                    "module_temp_c": temperature, "module_id": module_id,
                                    "peer_median_a": None,
                                    "fault_label": fault_key, "raw_fields": row,
                                    "column_mapping_status": "recognized"}
            count += 1
            yield sample
    if not count:
        raise ValueError("La Reunion CSV fields unsupported or no mapped electrical/time rows found")


def _adapt_elpv(dataset, files):
    csvs = [p for p in files if p.suffix.lower() == ".csv"]
    if not csvs:
        raise ValueError("ELPV importer requires the labels CSV and grayscale images")
    count = 0
    warnings = Counter()
    for csv_path in csvs:
      with csv_path.open("r", encoding="utf-8-sig") as stream:
        for row_no, line in enumerate(stream, 1):
            text = line.strip()
            if not text:
                continue
            # Upstream labels.csv is headerless and space-delimited (multiple
            # spaces are common); also accept comma/semicolon copies.
            values = [x.strip() for x in (text.split(",") if "," in text else
                                           text.split(";") if ";" in text else text.split())]
            if len(values) < 3:
                warnings["malformed_row"] += 1
                continue
            image_value = values[0]
            try:
                probability = float(values[1])
            except (TypeError, ValueError):
                warnings["invalid_probability"] += 1
                continue
            if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
                warnings["invalid_probability"] += 1
                continue
            image_path = (csv_path.parent / image_value).resolve()
            try:
                image_path.relative_to(csv_path.parent.resolve())
            except ValueError as exc:
                raise ValueError(f"ELPV label path escapes dataset directory at row {row_no}") from exc
            if not image_path.is_file():
                warnings["missing_image"] += 1
                continue
            if image_path.read_bytes()[:256].startswith(LFS_POINTER):
                raise ValueError(f"ELPV Git LFS pointer is not image data at row {row_no}")
            sample = _base_sample(dataset["id"], image_value, _sha256_file(image_path),
                                  sample_type="el_image_classification",
                                  label="defect_probability", group=image_path.stem,
                                  modality="electroluminescence", asset_granularity="solar_cell_crop")
            sample["properties"] = {"image_path": str(image_path), "defect_probability": probability,
                                    "cell_type": values[2].strip(), "row_number": row_no}
            count += 1
            if warnings:
                sample["normalization_warning_counts_so_far"] = dict(warnings)
            yield sample
    if not count:
        raise ValueError(f"ELPV labels contain no valid rows; zero normalized samples; dropped={dict(warnings)}")


def _check_adapter_rows(dataset_id, adapter, files):
    iterator = iter(adapter(_dataset(dataset_id), files))
    try:
        first = next(iterator)
    except StopIteration as exc:
        raise ValueError(f"{dataset_id} importer produced zero normalized samples") from exc
    return itertools.chain((first,), iterator)


ADAPTERS = {"raptor_infrared": _adapt_raptor, "dm_pv": _adapt_dm_pv,
            "deepsolareye": _adapt_deepsolareye, "tecnalia_fdd": _adapt_tecnalia,
            "reunion_shading": _adapt_reunion, "elpv": _adapt_elpv}


def normalize_dataset(dataset_id, *, raw_root=DEFAULT_RAW_ROOT, source_path=None,
                      normalized_root=NORMALIZED_ROOT, registry_path=REGISTRY_PATH,
                      allow_noncommercial=False, accept_unverified_license=False):
    item = _dataset(dataset_id, registry_path)
    license_id = str(item.get("license", "unknown")).upper()
    is_noncommercial = "NC" in license_id
    is_unknown = license_id in ("UNKNOWN", "NOASSERTION", "")
    if is_noncommercial and not allow_noncommercial:
        raise ValueError("dataset is non-commercial; pass --allow-noncommercial for local research-only use")
    if is_unknown and not accept_unverified_license:
        raise ValueError("dataset license is unverified; pass --accept-unverified-license for local review only")
    raw_files = _walk_raw(item, raw_root, source_path)
    adapter = ADAPTERS.get(dataset_id)
    if adapter is None:
        raise ValueError("no importer registered for dataset")
    samples_iter = _check_adapter_rows(dataset_id, adapter, raw_files)
    groups = {}
    sample_count = 0
    warning_counts = Counter()
    temp_fd, temp_name = tempfile.mkstemp(prefix="pvom-normalize-", suffix=".jsonl")
    os.close(temp_fd)
    temp_path = Path(temp_name)
    try:
      with temp_path.open("w", encoding="utf-8", newline="\n") as temp_stream:
        for sample in samples_iter:
            group_id = sample["group_id"]
            if group_id not in groups:
                groups[group_id] = len(groups)
            warning_counts.update(sample.pop("normalization_warning_counts_so_far", {}))
            if sample.get("properties", {}).get("column_mapping_status") == "recognized":
                warning_counts["electrical_rows_with_recognized_mapping"] += 1
            temp_stream.write(json.dumps(sample, ensure_ascii=False, allow_nan=False) + "\n")
            sample_count += 1
    except Exception:
      temp_path.unlink(missing_ok=True)
      raise
    # Split at group/session granularity to prevent adjacent frames/cells from
    # the same module leaking across train/validation/test.
    all_groups = sorted(groups)
    split_by_group = {}
    for group_id in all_groups:
        bucket = int(_stable_id(dataset_id, group_id)[:8], 16) % 10
        split_by_group[group_id] = "test" if bucket == 0 else "validation" if bucket == 1 else "train"
    # Peer baseline uses only other devices in the same dataset and time bucket.
    # It is computed independently per split, so evaluation rows never borrow a
    # reference derived from training/validation labels.
    electrical_values = defaultdict(list)
    with temp_path.open("r", encoding="utf-8") as temp_stream:
        for line in temp_stream:
            sample = json.loads(line)
            props = sample.get("properties", {})
            current = _finite_nonnegative(props.get("current_a"))
            if current is not None:
                split = split_by_group[sample["group_id"]]
                peer_key = (split, _group_bucket(sample))
                electrical_values[peer_key].append((sample["group_id"], current))
    peer_median = {group: statistics.median(values) for group, values in electrical_values.items() if values}
    output_root = Path(normalized_root) / dataset_id
    output_root.mkdir(parents=True, exist_ok=True)
    sample_path = output_root / "samples.jsonl"
    label_counts = Counter()
    with sample_path.open("w", encoding="utf-8", newline="\n") as stream, temp_path.open("r", encoding="utf-8") as temp_stream:
        for line in temp_stream:
            sample = json.loads(line)
            sample["split"] = split_by_group[sample["group_id"]]
            sample["license"] = item["license"]
            sample["source_url"] = item["source_url"]
            props = sample.setdefault("properties", {})
            if sample.get("sample_type") == "electrical_timeseries":
                current = _finite_nonnegative(props.get("current_a"))
                split = split_by_group[sample["group_id"]]
                peer_key = (split, _group_bucket(sample))
                peers = [value for group, value in electrical_values.get(peer_key, [])
                         if group != sample["group_id"]]
                if current is not None and len(peers) >= 2:
                    props["peer_median_a"] = round(statistics.median(peers), 6)
                    props["peer_reference_kind"] = "same_split_same_hour_other_device_median"
                    props["peer_count"] = len(peers)
            stream.write(json.dumps(sample, ensure_ascii=False, allow_nan=False) + "\n")
            label_counts[str(sample.get("label"))] += 1
    temp_path.unlink(missing_ok=True)
    manifest = {"schema_version": 1, "dataset_id": dataset_id, "title": item["title"],
                "license": item["license"], "source_url": item["source_url"],
                "citation": item.get("citation"), "sample_count": sample_count,
                "group_count": len(groups), "split_group_counts": dict(Counter(split_by_group.values())),
                "label_counts": dict(label_counts),
                "normalization_warning_counts": dict(warning_counts),
                "source_files": [{"name": str(p.name), "size_bytes": p.stat().st_size,
                                   "sha256": _sha256_file(p)} for p in raw_files],
                "samples_file": str(sample_path), "commercial_use_allowed_by_registry": not is_noncommercial and not is_unknown,
                "research_only_acknowledged": bool(allow_noncommercial),
                "unverified_license_acknowledged": bool(accept_unverified_license),
                "raw_data_packaged": False, "notes": item.get("limitations", [])}
    manifest_path = output_root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def iter_samples(dataset_id, *, normalized_root=NORMALIZED_ROOT, split=None, limit=None):
    path = Path(normalized_root) / dataset_id / "samples.jsonl"
    if not path.is_file():
        raise ValueError(f"normalized samples not found: {path}")
    count = 0
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                sample = json.loads(line)
                count += 1
                if count > MAX_ROWS:
                    raise ValueError("normalized sample limit exceeded")
                if split and sample.get("split") != split:
                    continue
                yield sample
                if limit is not None and count >= limit:
                    return


def load_samples(dataset_id, *, normalized_root=NORMALIZED_ROOT, split=None, limit=None):
    return list(iter_samples(dataset_id, normalized_root=normalized_root, split=split, limit=limit))


def inventory(*, raw_root=DEFAULT_RAW_ROOT, normalized_root=NORMALIZED_ROOT, registry_path=REGISTRY_PATH):
    result = []
    for dataset in list_sources(registry_path):
        raw_dir = Path(raw_root) / dataset["id"]
        raw_manifest = raw_dir / "manifest.json"
        normalized_manifest = Path(normalized_root) / dataset["id"] / "manifest.json"
        raw = json.loads(raw_manifest.read_text(encoding="utf-8")) if raw_manifest.is_file() else None
        normalized = json.loads(normalized_manifest.read_text(encoding="utf-8")) if normalized_manifest.is_file() else None
        raw_summary = ({"file_count": len(raw.get("files", [])),
                        "downloaded_by_tool": bool(raw.get("downloaded_by_tool")),
                        "created_manifest": raw_manifest.exists()} if raw else None)
        normalized_summary = ({"sample_count": normalized.get("sample_count", 0),
                               "group_count": normalized.get("group_count", 0),
                               "label_counts": normalized.get("label_counts", {}),
                               "split_group_counts": normalized.get("split_group_counts", {}),
                               "normalization_warning_counts": normalized.get("normalization_warning_counts", {}),
                               "license": normalized.get("license"),
                               "raw_data_packaged": False} if normalized else None)
        result.append({"dataset_id": dataset["id"], "title": dataset["title"],
                       "license": dataset["license"], "source_url": dataset["source_url"],
                       "license_gate": ("noncommercial_ack_required" if "NC" in dataset["license"].upper()
                                        else "rights_review_required" if dataset["license"].upper() in ("UNKNOWN", "NOASSERTION")
                                        else "redistribution_allowed_with_attribution"),
                        "raw_ready": bool(raw), "normalized_ready": bool(normalized),
                        "raw_summary": raw_summary, "normalized_summary": normalized_summary,
                        "adapter": dataset["adapter"], "limitations": dataset.get("limitations", [])})
    return result


def preview(dataset_id, *, limit=50, split=None, normalized_root=NORMALIZED_ROOT):
    try:
        limit = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit must be an integer") from exc
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    path = Path(normalized_root) / dataset_id / "samples.jsonl"
    if not path.is_file():
        raise ValueError(f"normalized samples not found: {path}")
    samples = []
    total = 0
    count = 0
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            count += 1
            if count > MAX_ROWS:
                raise ValueError("sample preview scan limit exceeded")
            sample = json.loads(line)
            if split and sample.get("split") != split:
                continue
            total += 1
            if len(samples) < limit:
                # Do not expose absolute local paths or raw row blobs through API preview.
                safe = {k: v for k, v in sample.items()
                        if k not in ("source_file_sha256", "source_relative_path")}
                props = dict(safe.get("properties", {}))
                props.pop("image_path", None)
                props.pop("raw_fields", None)
                props.pop("annotation_row", None)
                props.pop("image_path_pair", None)
                safe["properties"] = props
                samples.append(safe)
    return {"dataset_id": dataset_id, "split": split, "total_count": total,
            "samples": samples, "simulation_only": False,
            "benchmark_only": True}


def replay_samples(dataset_id, *, normalized_root=NORMALIZED_ROOT, split="test"):
    """Deterministic rule-based evidence replay, not a trained detector."""
    samples = load_samples(dataset_id, normalized_root=normalized_root, split=split)
    summary = {"dataset_id": dataset_id, "split": split, "sample_count": len(samples),
               "method": "ground-truth-label inventory only; no learned inference",
               "labels": dict(Counter(str(s.get("label")) for s in samples)),
               "groups": len({s.get("group_id") for s in samples}),
               "simulation_only": False,
               "limitations": ["No production classifier is trained or claimed by this replay.",
                               "Dataset labels describe dataset-specific tasks and cannot be mapped directly to site root cause."]}
    return summary


def evaluate_pilot_samples(samples, *, irradiance_min=200.0, peer_ratio_threshold=0.8,
                           open_circuit_ratio=0.2):
    """Evaluate labeled electrical time-series samples with conservative rules.

    Expected normalized properties: current, peer_median, irradiance, fault_label,
    module_id and timestamp. Samples lacking valid conditions are counted as
    review-required. All splitting remains group-based in normalize_dataset.
    """
    confusion = defaultdict(Counter)
    reasons = Counter()
    for sample in samples:
        p = sample.get("properties", {})
        label = str(sample.get("label") or "unknown")
        current = _finite_nonnegative(p.get("current_a", p.get("current")))
        peers = _finite_nonnegative(p.get("peer_median_a", p.get("peer_median")))
        irradiance = _finite_nonnegative(p.get("irradiance_w_m2", p.get("irradiance")))
        if current is None or peers is None or irradiance is None:
            predicted, reason = "review", "missing_electrical_or_environment_channels"
        elif irradiance < irradiance_min:
            predicted, reason = "review", "low_irradiance"
        elif peers <= 0:
            predicted, reason = "review", "invalid_peer_baseline"
        else:
            ratio = current / peers
            if ratio < open_circuit_ratio:
                predicted, reason = "open_circuit_candidate", "current_below_open_circuit_ratio"
            elif ratio < peer_ratio_threshold:
                predicted, reason = "low_current_ambiguous", "soiling_shading_or_electrical_review"
            else:
                predicted, reason = "no_current_anomaly", "peer_current_within_threshold"
        confusion[label][predicted] += 1
        reasons[reason] += 1
    per_class = {}
    for label, predictions in confusion.items():
        positives = sum(predictions.values())
        hit = predictions.get(label, 0)
        # Rule classes intentionally do not map one-to-one to all dataset labels.
        per_class[label] = {"count": positives, "predictions": dict(predictions),
                            "exact_label_accuracy": hit / positives if positives else None,
                            "mapping_warning": "exact-label metric is diagnostic only; review mapping before comparing classes"}
    return {"sample_count": sum(sum(v.values()) for v in confusion.values()),
            "confusion": {k: dict(v) for k, v in confusion.items()},
            "per_class": per_class, "review_reason_counts": dict(reasons),
            "method": "conservative peer-current rules; ambiguous low-current cases require visual/IV/manual corroboration",
            "not_site_calibrated": True, "not_for_dispatch": True}


def evaluate_dataset(dataset_id, *, split="test", normalized_root=NORMALIZED_ROOT):
    item = _dataset(dataset_id)
    sample_path = Path(normalized_root) / dataset_id / "samples.jsonl"
    if not sample_path.is_file():
        raise ValueError(f"normalized samples not found: {sample_path}")
    manifest_path = sample_path.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    if item["adapter"] in ("tecnalia_fdd", "reunion_shading") and not manifest.get("normalization_warning_counts", {}).get("electrical_rows_with_recognized_mapping"):
        return {"dataset_id": dataset_id, "split": split, "status": "mapping_required",
                "sample_count": 0, "mapping_required": True,
                "message": "This normalized dataset has no recognized electrical column mapping; add a dataset-specific mapping before computing scores.",
                "license": item["license"], "source_url": item["source_url"],
                "dataset_limitations": item.get("limitations", [])}
    samples = load_samples(dataset_id, normalized_root=normalized_root, split=split)
    if item["adapter"] in ("tecnalia_fdd", "reunion_shading"):
        usable = [s for s in samples if s.get("sample_type") == "electrical_timeseries"
                  and _finite_nonnegative(s.get("properties", {}).get("current_a")) is not None
                  and _finite_nonnegative(s.get("properties", {}).get("irradiance_w_m2")) is not None
                  and _finite_nonnegative(s.get("properties", {}).get("peer_median_a")) is not None]
        if not usable:
            return {"dataset_id": dataset_id, "split": split, "status": "peer_baseline_required",
                    "sample_count": len(samples), "mapping_required": False,
                    "usable_count": 0, "missing_count": len(samples), "usable_fraction": 0.0,
                    "message": "Mapped columns exist, but this split has no same-time other-device peer baseline; add synchronized peer channels or select a split with enough peers.",
                    "license": item["license"], "source_url": item["source_url"],
                    "dataset_limitations": item.get("limitations", [])}
        result = evaluate_pilot_samples(samples)
        result.update(usable_count=len(usable), missing_count=len(samples)-len(usable),
                      usable_fraction=len(usable)/len(samples))
    else:
        result = replay_samples(dataset_id, normalized_root=normalized_root, split=split)
    result["license"] = item["license"]
    result["source_url"] = item["source_url"]
    result["dataset_limitations"] = item.get("limitations", [])
    return result


def compare_datasets(ids, split="test", normalized_root=NORMALIZED_ROOT):
    return {key: evaluate_dataset(key, split=split, normalized_root=normalized_root)
            for key in dict.fromkeys(ids)}


def _finite_nonnegative(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and result >= 0 else None


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description="License-aware photovoltaic evidence dataset importer")
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("list", help="list registered datasets and license gates")
    status = subs.add_parser("status", help="show raw/normalized inventory")
    status.add_argument("--raw-root", default=str(DEFAULT_RAW_ROOT))
    status.add_argument("--normalized-root", default=str(NORMALIZED_ROOT))
    for command in ("prepare", "normalize"):
        p = subs.add_parser(command)
        p.add_argument("dataset_id")
        p.add_argument("--source", dest="source_path")
        p.add_argument("--download", action="store_true")
        p.add_argument("--accepted-license")
        p.add_argument("--allow-noncommercial", action="store_true")
        p.add_argument("--accept-unverified-license", action="store_true")
    for command in ("replay", "evaluate"):
        p = subs.add_parser(command)
        p.add_argument("dataset_id")
        p.add_argument("--split", default="test")
    args = parser.parse_args(argv)
    if args.command == "list":
        result = list_sources()
    elif args.command == "status":
        result = inventory(raw_root=args.raw_root, normalized_root=args.normalized_root)
    elif args.command == "prepare":
        result = prepare_raw(args.dataset_id, source_path=args.source_path, download=args.download,
                             accepted_license=args.accepted_license)
    elif args.command == "normalize":
        result = normalize_dataset(args.dataset_id, source_path=args.source_path,
                                   allow_noncommercial=args.allow_noncommercial,
                                   accept_unverified_license=args.accept_unverified_license)
    elif args.command == "replay":
        result = replay_samples(args.dataset_id, split=args.split)
    else:
        result = evaluate_dataset(args.dataset_id, split=args.split)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
