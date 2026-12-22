"""Synthetic design/preflight tests; AFNI is not invoked."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import jsonschema
import nibabel as nib
import numpy as np

from afni_task_preflight import HERE, InputError, preflight, read_document, validate_pair


def load(name):
    return json.loads((HERE / name).read_text())


class TestPreflight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.collection = self.root / "collection"
        self.collection.mkdir()
        self.protocol_path = self.root / "protocol.json"
        self.destination = self.root / "preview"
        self.m = load("afni_task_block_manifest.example.json")
        self.p = load("afni_task_block_protocol.example.json")
        for run in self.m["runs"]:
            self.image(run["bold"], (4, 4, 4, 90))
        self.image(self.m["anatomy"]["native"], (4, 4, 4))
        norm = self.m["normalization"]
        self.image(norm["template"], (4, 4, 4, 2))
        self.image(norm["warped_anatomy"], (4, 4, 4))
        self.image(norm["nonlinear_warp"], (4, 4, 4, 3))
        self.write(norm["affine"], "1 0 0 0 0 1 0 0 0 0 1 0\n")
        self.p["template_sha256"] = hashlib.sha256((self.collection / norm["template"]).read_bytes()).hexdigest()
        self.write(self.m["timing"]["auditory"], "10 70\n12 72\n10 70\n")
        self.write(self.m["timing"]["visual"], "40 100\n42 102\n40 100\n")

    def write(self, name, content):
        path = self.collection / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def image(self, name, shape, tr=2, shift=0, timing=True):
        path = self.collection / name
        path.parent.mkdir(parents=True, exist_ok=True)
        affine = np.eye(4)
        affine[0, 3] = shift
        image = nib.Nifti1Image(np.zeros(shape, dtype=np.float32), affine)
        image.header.set_xyzt_units("mm", "sec")
        if len(shape) == 4:
            image.header.set_zooms((1, 1, 1, tr))
        if len(shape) == 4 and timing:
            image.header.set_dim_info(slice=2)
            image.header.set_slice_times((0, .5, 1, 1.5))
        nib.save(image, str(path))

    def save_docs(self):
        self.write("manifest.json", json.dumps(self.m))
        self.protocol_path.write_text(json.dumps(self.p))

    def run_preflight(self):
        self.save_docs()
        return preflight(self.collection, self.protocol_path, self.destination)

    def assert_reject(self, fragment):
        with self.assertRaisesRegex((InputError, ValueError), fragment):
            self.run_preflight()
        self.assertFalse(self.destination.exists())
        self.assertFalse(list(self.root.glob(".afni-preflight-*")))

    def test_schemas_and_four_examples(self):
        for schema in ("manifest", "protocol"):
            s = load(f"afni_task_{schema}.schema.json")
            jsonschema.Draft202012Validator.check_schema(s)
            for design in ("block", "event"):
                jsonschema.Draft202012Validator(s).validate(load(f"afni_task_{design}_{schema}.example.json"))

    def test_success_command_and_no_source_changes(self):
        self.save_docs()
        before = {p.relative_to(self.collection): p.read_bytes() for p in self.collection.rglob("*") if p.is_file()}
        report = preflight(self.collection, self.protocol_path, self.destination)
        argv = report["argv"]
        self.assertEqual(argv[:3], ["afni_proc.py", "-subj_id", "sub01"])
        self.assertEqual(argv[argv.index("-dsets")+1:argv.index("-blocks")],
                         [f"inputs/run-{i:03}.nii.gz" for i in range(1,4)])
        self.assertEqual(argv[argv.index("-gltsym")+1], "SYM: -1*cond_auditory +1*cond_visual")
        self.assertIn("BLOCK(20,1)", argv)
        for flag in ("-execute", "-GOFORIT", "-allzero_OK", "-regress_stim_times_offset"):
            self.assertNotIn(flag, argv)
        self.assertEqual([r["retained"] for r in report["runs"]], [88,88,88])
        self.assertEqual(report, json.loads((self.destination / "preflight.json").read_text()))
        self.assertEqual(before, {p.relative_to(self.collection): p.read_bytes() for p in self.collection.rglob("*") if p.is_file()})
        self.assertTrue((self.destination / "inputs/run-001.nii.gz").is_file())

    def test_one_run_no_blur_no_censor_no_tshift(self):
        self.m["runs"] = self.m["runs"][:1]
        self.p["slice_timing"] = "omit"
        self.p["smoothing_fwhm_mm"] = 0
        self.p["censor"].update(motion_enorm_limit=None, outlier_fraction=None)
        for name in self.m["timing"].values():
            self.write(name, "10 70\n")
        plan = self.run_preflight()
        for flag in ("-blur_size", "-tshift_opts_ts", "-regress_censor_motion", "-regress_censor_outliers"):
            self.assertNotIn(flag, plan["argv"])

    def test_acquired_timing_and_runwise_censor(self):
        self.p["timing_origin"] = "acquired"
        self.p["censor"]["external"] = "require"
        self.m["external_censor"] = {"file":"mask.1D","origin":"acquired"}
        self.write("mask.1D", "\n".join((["0","0"] + ["1"] * 88) * 3))
        plan = self.run_preflight()
        self.assertEqual((self.destination / "inputs/timing-001.1D").read_text(), "6 66\n8 68\n6 66\n")
        self.assertEqual((self.destination / "inputs/censor.1D").read_text().split(), ["1"] * 264)
        self.assertEqual([r["after_external_censor"] for r in plan["runs"]], [88]*3)

    def test_condition_order(self):
        self.p["conditions"].reverse()
        plan = self.run_preflight()
        self.assertEqual((self.destination / "inputs/timing-001.1D").read_text(), "40 100\n42 102\n40 100\n")
        self.assertEqual(plan["argv"][plan["argv"].index("-regress_stim_labels")+1], "cond_visual")

    def test_bad_template(self):
        self.p["template_sha256"] = "0"*64
        self.assert_reject("SHA-256")

    def test_wrong_grid(self):
        self.image(self.m["runs"][1]["bold"], (4,4,4,90), shift=1)
        self.assert_reject("grid differs")

    def test_wrong_tr(self):
        self.image(self.m["runs"][1]["bold"], (4,4,4,90), tr=3)
        self.assert_reject("TR differs")

    def test_slice_timing_missing(self):
        self.image(self.m["runs"][0]["bold"], (4,4,4,90), timing=False)
        self.assert_reject("slice timing")

    def test_negative_timing_after_discard(self):
        self.p["timing_origin"] = "acquired"
        self.write(self.m["timing"]["auditory"], "1\n12\n10\n")
        self.assert_reject("outside retained")

    def test_empty_condition(self):
        self.write(self.m["timing"]["auditory"], "*\n*\n*\n")
        self.assert_reject("no events")

    def test_wrong_timing_row_count(self):
        self.write(self.m["timing"]["auditory"], "10\n")
        self.assert_reject("timing rows")

    def test_censor_wrong_length(self):
        self.p["censor"]["external"] = "require"
        self.m["external_censor"] = {"file":"mask.1D","origin":"retained"}
        self.write("mask.1D", "1")
        self.assert_reject("censor length")

    def test_censor_all_zero(self):
        self.p["censor"]["external"] = "require"
        self.m["external_censor"] = {"file":"mask.1D","origin":"retained"}
        self.write("mask.1D", "0 " * 264)
        self.assert_reject("insufficient volumes")

    def test_symlink_escape(self):
        outside = self.root / "escape.nii.gz"
        outside.write_bytes(b"data")
        target = self.collection / self.m["runs"][0]["bold"]
        target.unlink()
        target.symlink_to(outside)
        self.assert_reject("escapes collection")

    def test_unknown_contrast(self):
        self.p["contrasts"][0]["weights"] = {"unknown":1}
        self.assert_reject("Unknown condition")

    def test_zero_contrast(self):
        self.p["contrasts"][0]["weights"] = {"visual":0}
        self.assert_reject("All-zero contrast")

    def test_duplicate_run(self):
        self.m["runs"].append(self.m["runs"][0])
        self.assert_reject("Duplicate run")

    def test_duplicate_dataset(self):
        self.m["runs"][1]["bold"] = self.m["runs"][0]["bold"]
        self.assert_reject("Duplicate BOLD")

    def test_event_model_not_supported(self):
        with self.assertRaisesRegex(InputError, "BLOCK only"):
            validate_pair(load("afni_task_event_manifest.example.json"), load("afni_task_event_protocol.example.json"))

    def test_duplicate_key(self):
        self.protocol_path.write_text('{"schema_version":"0.1","schema_version":"0.1"}')
        with self.assertRaisesRegex(InputError, "Duplicate JSON"):
            read_document(self.protocol_path, "afni_task_protocol.schema.json")

    def test_nonfinite(self):
        self.protocol_path.write_text('{"x":1e999}')
        with self.assertRaisesRegex(InputError, "Nonfinite"):
            read_document(self.protocol_path, "afni_task_protocol.schema.json")

    def test_no_overwrite(self):
        self.run_preflight()
        with self.assertRaisesRegex(InputError, "fresh output"):
            self.run_preflight()


if __name__ == "__main__":
    unittest.main()
