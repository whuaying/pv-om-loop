import csv
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import evidence_datasets as ed
import admin


class EvidenceDatasetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pvom-evidence-test-"))

    def _write(self, path, text_or_bytes):
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text_or_bytes, bytes):
            path.write_bytes(text_or_bytes)
        else:
            path.write_text(text_or_bytes, encoding="utf-8")

    def test_registry_records_licenses_and_gates(self):
        rows = {row["id"]: row for row in ed.list_sources()}
        self.assertEqual(rows["raptor_infrared"]["license"], "MIT")
        self.assertIn("NC", rows["deepsolareye"]["license"])
        self.assertEqual(rows["tecnalia_fdd"]["license"], "CC-BY-4.0")
        self.assertEqual(rows["elpv"]["license"], "CC-BY-NC-SA-4.0")

    def test_dataset_processing_errors_are_shown_as_errors_in_audit_log(self):
        record = admin._parse_log({"id": 1, "ts": "2025-01-01 00:00:00",
                                   "action": "evidence_dataset_error", "detail": "bad archive"})
        self.assertEqual(record["status"], "异常")

    def test_preview_redacts_machine_paths_raw_rows_and_hashes(self):
        normalized = self.tmp / "normalized" / "raptor_infrared"
        normalized.mkdir(parents=True)
        sample = {"dataset_id": "raptor_infrared", "sample_id": "s1", "source_relative_path": "nested/image.jpg",
                  "source_file_sha256": "privatehash", "split": "test", "label": "Soiling",
                  "properties": {"image_path": "E:/secret/raw/image.jpg", "raw_fields": {"private": 1},
                                 "annotation_row": {"private": 2}, "safe_value": "thermal"}}
        (normalized / "samples.jsonl").write_text(json.dumps(sample) + "\n", encoding="utf-8")
        preview = ed.preview("raptor_infrared", normalized_root=self.tmp / "normalized")
        self.assertNotIn("privatehash", json.dumps(preview))
        self.assertNotIn("E:/secret", json.dumps(preview))
        self.assertNotIn("private", json.dumps(preview))
        self.assertEqual(preview["samples"][0]["properties"]["safe_value"], "thermal")
        with self.assertRaisesRegex(ValueError, "limit"):
            ed.preview("raptor_infrared", limit=1000, normalized_root=self.tmp / "normalized")

    def test_raptor_zip_with_real_top_directory_prefix_normalizes(self):
        archive = self.tmp / "raptor.zip"
        metadata = {"13357": {"image_filepath": "images/13357.jpg", "anomaly_class": "Soiling"}}
        image_bytes = b"real-jpeg-payload-fixture"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("InfraredSolarModules/images/13357.jpg", image_bytes)
            zf.writestr("InfraredSolarModules/module_metadata.json", json.dumps(metadata))
        ed.prepare_raw("raptor_infrared", raw_root=self.tmp / "raw", source_path=archive)
        normalized = ed.normalize_dataset("raptor_infrared", raw_root=self.tmp / "raw",
                                           normalized_root=self.tmp / "normalized")
        self.assertEqual(normalized["sample_count"], 1)
        sample = ed.load_samples("raptor_infrared", normalized_root=self.tmp / "normalized")[0]
        self.assertEqual(sample["label"], "Soiling")
        self.assertEqual(sample["root_category"], "soiling_or_surface_debris")
        self.assertEqual(sample["source_file_sha256"], hashlib.sha256(image_bytes).hexdigest())

    def test_elpv_headerless_multiple_space_labels_and_warning_accounting(self):
        source = self.tmp / "elpv-source"
        source.mkdir()
        (source / "labels.csv").write_text(
            "src/elpv_dataset/data/images/001.png  0.84  mono-\nmalformed\nsrc/elpv_dataset/data/images/002.png 0.12 poly-\n",
            encoding="utf-8")
        image_dir = source / "src" / "elpv_dataset" / "data" / "images"
        image_dir.mkdir(parents=True)
        (image_dir / "001.png").write_bytes(b"gray-1")
        (image_dir / "002.png").write_bytes(b"gray-2")
        normalized = ed.normalize_dataset("elpv", source_path=source,
                                           normalized_root=self.tmp / "normalized",
                                           allow_noncommercial=True)
        self.assertEqual(normalized["sample_count"], 2)
        self.assertEqual(normalized["normalization_warning_counts"].get("malformed_row"), 1)
        rows = ed.load_samples("elpv", normalized_root=self.tmp / "normalized")
        self.assertEqual(rows[0]["properties"]["defect_probability"], 0.84)
        self.assertEqual(rows[0]["properties"]["cell_type"], "mono-")

    def test_empty_adapter_cannot_write_success_manifest(self):
        source = self.tmp / "elpv-empty"
        source.mkdir()
        self._write(source / "labels.csv", "garbage\n")
        with self.assertRaisesRegex(ValueError, "zero normalized samples|no valid ELPV rows"):
            ed.normalize_dataset("elpv", source_path=source,
                                 normalized_root=self.tmp / "normalized",
                                 allow_noncommercial=True)

    def test_noncommercial_and_unknown_license_require_acknowledgement(self):
        source = self.tmp / "labels.csv"
        self._write(source, "image,loss\nimg.jpg,0.3\n")
        self._write(source.parent / "img.jpg", b"jpg")
        with self.assertRaisesRegex(ValueError, "non-commercial"):
            ed.normalize_dataset("deepsolareye", source_path=self.tmp,
                                 normalized_root=self.tmp / "normalized")
        with self.assertRaisesRegex(ValueError, "unverified"):
            ed.normalize_dataset("dm_pv", source_path=self.tmp)

    def test_electrical_replay_marks_missing_channels_as_review(self):
        samples = [{"label": "shading", "properties": {"current_a": 1, "peer_median_a": 10, "irradiance_w_m2": 800}},
                   {"label": "unknown", "properties": {}}]
        result = ed.evaluate_pilot_samples(samples)
        self.assertEqual(result["sample_count"], 2)
        self.assertEqual(result["review_reason_counts"]["missing_electrical_or_environment_channels"], 1)
        self.assertTrue(result["not_for_dispatch"])

    def test_tecnalia_actual_style_columns_normalize_and_evaluate_with_peers(self):
        source = self.tmp / "tecnalia"
        source.mkdir()
        self._write(source / "measurements.csv",
                    "Timestamp;Module;MPP Current (A);MPP Voltage (V);POA Irradiance (W/m2);Module Temperature (C);Failure Mode\n"
                    "2025-01-01T10:00:00Z;M1;8;30;800;35;healthy\n"
                    "2025-01-01T10:00:00Z;M2;6;30;800;35;healthy\n"
                    "2025-01-01T10:00:00Z;M3;4;30;800;35;series resistance\n"
                    "2025-01-01T11:00:00Z;M1;7;30;750;36;healthy\n")
        normalized = ed.normalize_dataset("tecnalia_fdd", source_path=source,
                                           normalized_root=self.tmp / "normalized")
        rows = ed.load_samples("tecnalia_fdd", normalized_root=self.tmp / "normalized")
        low = next(row for row in rows if row["properties"]["current_a"] == 4)
        self.assertEqual(low["label"], "series resistance")
        self.assertEqual(low["root_category"], "electrical_or_module_degradation")
        self.assertEqual(low["properties"]["peer_median_a"], 7)
        self.assertEqual(normalized["sample_count"], 4)
        full = ed.compare_datasets(["tecnalia_fdd"], split=None, normalized_root=self.tmp / "normalized")["tecnalia_fdd"]
        self.assertEqual(full["missing_count"], 1)
        self.assertEqual(full["usable_fraction"], .75)
        self.assertEqual(sum(sum(row.values()) for row in full["confusion"].values()), 4)
        result = ed.evaluate_dataset("tecnalia_fdd", split="train", normalized_root=self.tmp / "normalized")
        self.assertNotEqual(result.get("status"), "mapping_required")
        self.assertEqual(low["properties"]["irradiance_w_m2"], 800)
        self.assertEqual(full["review_reason_counts"]["missing_electrical_or_environment_channels"], 1)
        self.assertEqual(result["sample_count"], sum(row["split"] == "train" for row in rows))

    def test_reunion_actual_style_ac_dc_shading_columns_normalize(self):
        source = self.tmp / "reunion"
        source.mkdir()
        self._write(source / "plant.csv",
                    "Timestamp;Inverter;DC Current (A);DC Power (W);AC Power (W);Irradiance (W/m2);Shading Fault\n"
                    "2022-01-01T10:00:00Z;INV1;3;900;850;700;partial shade\n")
        normalized = ed.normalize_dataset("reunion_shading", source_path=source,
                                           normalized_root=self.tmp / "normalized")
        sample = ed.load_samples("reunion_shading", normalized_root=self.tmp / "normalized")[0]
        self.assertEqual(normalized["sample_count"], 1)
        self.assertEqual(sample["properties"]["current_a"], 3)
        self.assertEqual(sample["root_category"], "shading_or_occlusion")

    def test_dm_pv_lfs_pointer_is_rejected_before_normalization(self):
        self._write(self.tmp / "labels.csv", "filename,class\nimage.jpg,Single Hotspot\n")
        self._write(self.tmp / "image.jpg", b"version https://git-lfs.github.com/spec/v1\noid sha256:deadbeef\n")
        with self.assertRaisesRegex(ValueError, "Git LFS pointer"):
            ed.normalize_dataset("dm_pv", source_path=self.tmp, accept_unverified_license=True)


if __name__ == "__main__":
    unittest.main()
