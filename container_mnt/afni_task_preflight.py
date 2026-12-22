"""Milestone B: validate and compile, never execute AFNI or modify inputs."""
import argparse
import hashlib
from decimal import Decimal
import json
import math
import re
import shutil
import sys
import tempfile
from pathlib import Path

import jsonschema
import nibabel as nib
import numpy as np

HERE = Path(__file__).resolve().parent
ID = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
REL = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*")
RECIPE = "prepared_standard_block_v0.1"


class InputError(ValueError):
    """An incompatible or invalid input."""


def require(ok, message):
    if not ok:
        raise InputError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def finite_float(token):
    value = float(token)
    require(math.isfinite(value), f"Nonfinite number: {token}")
    return value


def read_document(path, schema_name):
    raw = path.read_text(encoding="utf-8")
    doc = json.loads(raw, object_pairs_hook=unique_object,
                     parse_float=finite_float, parse_constant=finite_float)
    schema = json.loads((HERE / schema_name).read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    error = next(iter(validator.iter_errors(doc)), None)
    if error:
        field = ".".join(map(str, error.absolute_path)) or "<root>"
        raise InputError(f"{path.name}: {field}: {error.message}")
    return doc, raw


def ids(items, kind):
    values = [item["id"] for item in items]
    require(all(ID.fullmatch(v) for v in values), f"Invalid {kind} ID")
    require(len(set(values)) == len(values), f"Duplicate {kind} IDs")
    return values


def validate_pair(manifest, protocol):
    for key in ("participant_id",):
        require(ID.fullmatch(manifest[key]), f"Invalid {key}")
    for key in ("protocol_id", "template_id"):
        require(ID.fullmatch(protocol[key]), f"Invalid {key}")
    run_ids = ids(manifest["runs"], "run")
    condition_ids = ids(protocol["conditions"], "condition")
    ids(protocol["contrasts"], "contrast")
    require(set(manifest["timing"]) == set(condition_ids),
            "Timing keys must exactly match protocol conditions")
    require(manifest["normalization"]["template_id"] == protocol["template_id"],
            "Template IDs differ")
    require(("external_censor" in manifest) == (protocol["censor"]["external"] == "require"),
            "External censor does not match protocol policy")
    require(all(c["basis"] == "BLOCK" for c in protocol["conditions"]),
            "Milestone B supports fixed-duration BLOCK only; event models are deferred")
    for contrast in protocol["contrasts"]:
        weights = contrast["weights"]
        require(set(weights) <= set(condition_ids), f"Unknown condition in {contrast['id']}")
        require(any(weights.values()), f"All-zero contrast: {contrast['id']}")
        require(all(math.isfinite(v) for v in weights.values()), "Nonfinite contrast")
    return run_ids, condition_ids


def input_path(root, name):
    require(REL.fullmatch(name) and not {".", ".."}.intersection(name.split("/")),
            f"Unsafe relative path: {name!r}")
    try:
        resolved = (root / name).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise InputError(f"Missing/unreadable input: {name}") from exc
    require(resolved.is_relative_to(root), f"Path escapes collection: {name}")
    require(resolved.is_file() and resolved.stat().st_size > 0,
            f"Expected nonempty file: {name}")
    return resolved


def nifti_suffix(name):
    for suffix in (".nii.gz", ".nii"):
        if name.endswith(suffix):
            return suffix
    raise InputError(f"Only NIfTI images supported in this milestone: {name}")


def read_image(path):
    image = nib.load(str(path))
    require(isinstance(image, (nib.Nifti1Image, nib.Nifti2Image)), f"Not NIfTI: {path.name}")
    require(len(image.shape) >= 3 and all(n > 0 for n in image.shape),
            f"Invalid dimensions: {path.name}")
    require(image.header.get_xyzt_units()[0] == "mm", f"Expected mm geometry: {path.name}")
    require(int(image.header["sform_code"]) or int(image.header["qform_code"]),
            f"Missing spatial transform: {path.name}")
    require(np.isfinite(image.affine).all() and abs(np.linalg.det(image.affine[:3, :3])) > 1e-10,
            f"Invalid spatial transform: {path.name}")
    return image


def same_grid(a, b):
    return a.shape[:3] == b.shape[:3] and np.allclose(a.affine, b.affine, rtol=0, atol=1e-4)


def run_info(image, path, slice_policy):
    require(len(image.shape) == 4 and image.shape[3] > 1,
            f"Expected 4D BOLD: {path.name}")
    time_unit = image.header.get_xyzt_units()[1]
    scale = {"sec": 1, "msec": .001, "usec": .000001}.get(time_unit)
    require(scale is not None, f"Unknown TR units: {path.name}")
    tr = float(image.header.get_zooms()[3]) * scale
    require(math.isfinite(tr) and tr > 0, f"Invalid TR: {path.name}")
    if slice_policy == "header_to_tr_start":
        try:
            require(image.header.get_dim_info()[2] == 2, "Slice axis must be z")
            timing = image.header.get_slice_times()
            require(len(timing) == image.shape[2] and all(t is not None for t in timing),
                    "Incomplete slice timing")
            require(all(math.isfinite(t) and 0 <= t * scale < tr for t in timing),
                    "Slice offsets outside TR")
        except (ValueError, nib.spatialimages.HeaderDataError) as exc:
            raise InputError(f"Invalid or missing slice timing: {path.name}: {exc}") from exc
    return image.shape[3], tr


def normalized_timing(path, counts, tr, discard, origin, duration):
    rows = path.read_text(encoding="utf-8").splitlines()
    require(len(rows) == len(counts), f"{path.name}: expected {len(counts)} timing rows")
    output, events = [], 0
    for index, (row, count) in enumerate(zip(rows, counts), 1):
        tokens = row.split()
        require(tokens, f"{path.name}: empty timing row {index}; use *")
        if tokens == ["*"]:
            output.append("*")
            continue
        values = []
        for token in tokens:
            require(re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", token),
                    f"{path.name}: invalid BLOCK onset {token!r}")
            onset = finite_float(token)
            if origin == "acquired":
                onset -= discard * tr
            require(onset >= 0 and onset + duration <= (count - discard) * tr,
                    f"{path.name}: run {index} event outside retained acquisition")
            values.append(onset)
        require(values == sorted(values) and len(set(values)) == len(values),
                f"{path.name}: run {index} onsets must be strictly ordered")
        events += len(values)
        output.append(" ".join(format(v, ".17g") for v in values))
    require(events > 0, f"{path.name}: condition has no events")
    return "\n".join(output) + "\n"


def normalized_censor(path, counts, discard, origin):
    values = path.read_text(encoding="utf-8").split()
    require(all(v in ("0", "1") for v in values), "External censor must contain binary 0/1")
    lengths = counts if origin == "acquired" else [n - discard for n in counts]
    require(len(values) == sum(lengths), "External censor length does not match run volumes")
    if origin == "acquired":
        start, retained = 0, []
        for n in counts:
            retained.extend(values[start + discard:start + n])
            start += n
        values = retained
    return values


def numeric(value):
    require(math.isfinite(value), "Nonfinite numeric argument")
    return format(Decimal(str(value)), "f")


def compile_command(manifest, protocol, staged):
    """Compile validated values into relative argv; no shell invocation."""
    subject = manifest["participant_id"]
    conditions = protocol["conditions"]
    labels = {c["id"]: "cond_" + c["id"] for c in conditions}
    blocks = ["align", "tlrc", "volreg", "mask", "scale", "regress"]
    if protocol["slice_timing"] == "header_to_tr_start":
        blocks.insert(0, "tshift")
    if protocol["smoothing_fwhm_mm"]:
        blocks.insert(blocks.index("mask"), "blur")
    argv = ["afni_proc.py", "-subj_id", subject, "-script", "proc." + subject,
            "-out_dir", subject + ".results",
            "-dsets", *staged["runs"], "-blocks", *blocks,
            "-copy_anat", staged["native"], "-anat_has_skull", "no",
            "-tcat_remove_first_trs", str(int(protocol["discard_volumes_per_run"])),
            "-align_opts_aea", "-cost", "nmi", "-check_flip", "-giant_move",
            "-align_unifize_epi", "local",
            "-volreg_align_to", "MIN_OUTLIER", "-volreg_align_e2a", "-volreg_tlrc_warp",
            "-tlrc_base", staged["template"], "-tlrc_NL_warp",
            "-tlrc_NL_warped_dsets", staged["warped_anatomy"], staged["affine"], staged["nonlinear_warp"],
            "-mask_epi_anat", "yes",
            "-regress_stim_times", *[staged["timing"][c["id"]] for c in conditions],
            "-regress_stim_labels", *labels.values(),
            "-regress_stim_types", *["times" for c in conditions],
            "-regress_basis_multi", *[f"BLOCK({numeric(c['duration_seconds'])},1)" for c in conditions],
            "-regress_local_times", "-regress_apply_mot_types", "demean"]
    nuisance = protocol["nuisance"]
    if nuisance["motion"] == "demean_and_derivative":
        argv.append("deriv")
    if nuisance["motion_per_run"]:
        argv.append("-regress_motion_per_run")
    if nuisance["polort"] != "auto":
        argv += ["-regress_polort", str(int(nuisance["polort"]))]
    if "tshift" in blocks:
        argv += ["-tshift_interp", "-quintic", "-tshift_opts_ts", "-tzero", "0"]
    if "blur" in blocks:
        argv += ["-blur_size", numeric(protocol["smoothing_fwhm_mm"]), "-blur_in_mask", "yes"]
    censor = protocol["censor"]
    if censor["motion_enorm_limit"] is not None:
        argv += ["-regress_censor_motion", numeric(censor["motion_enorm_limit"]),
                 "-regress_censor_prev", "yes" if censor["previous_tr_on_motion"] else "no"]
    if censor["outlier_fraction"] is not None:
        argv += ["-regress_censor_outliers", numeric(censor["outlier_fraction"])]
    if "censor" in staged:
        argv += ["-regress_censor_extern", staged["censor"]]
    if protocol["contrasts"]:
        argv += ["-regress_opts_3dD", "-num_glt", str(len(protocol["contrasts"]))]
        for index, contrast in enumerate(protocol["contrasts"], 1):
            terms = []
            for cond in conditions:
                weight = contrast["weights"].get(cond["id"], 0)
                if weight:
                    sign = "+" if weight > 0 else "-"
                    terms.append(f"{sign}{numeric(abs(weight))}*{labels[cond['id']]}")
            argv += ["-gltsym", "SYM: " + " ".join(terms),
                     "-glt_label", str(index), "glt_" + contrast["id"]]
    argv += ["-regress_compute_fitts", "-regress_run_clustsim", "no",
             "-html_review_style", "basic"]
    return argv, labels


def preflight(collection, protocol_path, destination):
    root = collection.resolve(strict=True)
    require(root.is_dir(), "Expected participant collection directory")
    output = destination.resolve()
    require(not output.is_relative_to(root), "Output must be outside the input collection")
    require(not destination.exists() and not destination.is_symlink(), "Use a fresh output directory")
    manifest, manifest_raw = read_document(input_path(root, "manifest.json"), "afni_task_manifest.schema.json")
    protocol, protocol_raw = read_document(protocol_path, "afni_task_protocol.schema.json")
    run_ids, condition_ids = validate_pair(manifest, protocol)
    discard = int(protocol["discard_volumes_per_run"])
    with tempfile.TemporaryDirectory(prefix=".afni-preflight-", dir=output.parent) as temp:
        work = Path(temp)
        (work / "inputs").mkdir()
        stage = {"runs": [], "timing": {}}
        mapping = []

        def copy(name, stem, suffix):
            source = input_path(root, name)
            target = f"inputs/{stem}{suffix}"
            shutil.copyfile(source, work / target)
            mapping.append({"source": name, "staged": target})
            return target

        counts, trs, images, seen = [], [], [], set()
        for index, run in enumerate(manifest["runs"], 1):
            src = input_path(root, run["bold"])
            stat = src.stat()
            identity = (stat.st_dev, stat.st_ino)
            require(identity not in seen, "Duplicate BOLD dataset")
            seen.add(identity)
            target = copy(run["bold"], f"run-{index:03}", nifti_suffix(run["bold"]))
            stage["runs"].append(target)
            image = read_image(work / target)
            count, tr = run_info(image, work / target, protocol["slice_timing"])
            require(count - discard > 1, f"{run['id']}: insufficient post-discard volumes")
            if images:
                require(same_grid(images[0], image), f"{run['id']}: BOLD grid differs")
                require(math.isclose(tr, trs[0], rel_tol=0, abs_tol=1e-6), f"{run['id']}: TR differs")
            images.append(image)
            counts.append(count)
            trs.append(tr)

        native = manifest["anatomy"]["native"]
        stage["native"] = copy(native, "anat-native", nifti_suffix(native))
        anat = read_image(work / stage["native"])
        require(len(anat.shape) == 3, "Native anatomy must be 3D")
        norm = manifest["normalization"]
        for key in ("template", "warped_anatomy", "nonlinear_warp"):
            stage[key] = copy(norm[key], key, nifti_suffix(norm[key]))
        with (work / stage["template"]).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        require(digest == protocol["template_sha256"], "Template SHA-256 differs")
        template = read_image(work / stage["template"])
        warped = read_image(work / stage["warped_anatomy"])
        warp = read_image(work / stage["nonlinear_warp"])
        require(len(template.shape) in (3, 4), "Unexpected template dimensions")
        require(len(warped.shape) == 3 and same_grid(template, warped),
                "Warped anatomy must be 3D on template grid")
        require(warp.shape[3:] in ((3,), (1, 3)) and same_grid(template, warp),
                "Nonlinear warp must contain three components on template grid")
        require(norm["affine"].endswith(".1D"), "Expected affine .1D file")
        stage["affine"] = copy(norm["affine"], "affine", ".aff12.1D")
        affine = [finite_float(v) for v in (work / stage["affine"]).read_text().split()]
        require(len(affine) == 12 and abs(np.linalg.det(np.array(affine).reshape(3, 4)[:, :3])) > 1e-10,
                "Expected one nonsingular 3x4 affine")

        for index, cond in enumerate(protocol["conditions"], 1):
            name = manifest["timing"][cond["id"]]
            target = f"inputs/timing-{index:03}.1D"
            content = normalized_timing(input_path(root, name), counts, trs[0], discard,
                                        protocol["timing_origin"], cond["duration_seconds"])
            (work / target).write_text(content, encoding="utf-8")
            stage["timing"][cond["id"]] = target
            mapping.append({"source": name, "staged": target, "normalized": True})

        retained_counts = [n - discard for n in counts]
        kept = retained_counts.copy()
        if "external_censor" in manifest:
            external = manifest["external_censor"]
            values = normalized_censor(input_path(root, external["file"]), counts, discard, external["origin"])
            stage["censor"] = "inputs/censor.1D"
            (work / stage["censor"]).write_text("\n".join(values) + "\n", encoding="utf-8")
            mapping.append({"source": external["file"], "staged": stage["censor"], "normalized": True})
            offset = 0
            kept = []
            for length in retained_counts:
                kept.append(values[offset:offset + length].count("1"))
                offset += length
        require(all(n > 1 for n in kept), "External censor leaves insufficient volumes in a run")
        # Necessary but not sufficient: at least one baseline per run, motion columns, condition columns.
        motion_cols = 6 * (2 if protocol["nuisance"]["motion"] == "demean_and_derivative" else 1)
        motion_cols *= len(counts) if protocol["nuisance"]["motion_per_run"] else 1
        polort = protocol["nuisance"]["polort"]
        baseline_cols = len(counts) if polort == "auto" else len(counts) * (int(polort) + 1)
        require(sum(kept) > baseline_cols + motion_cols + len(condition_ids),
                "Insufficient observations for minimum model columns")
        argv, labels = compile_command(manifest, protocol, stage)
        report = {
            "status": "preflight_only", "recipe": RECIPE, "afni_target_version": "26.3.16",
            "runs": [{"id": rid, "tr_seconds": tr, "acquired": n, "retained": ret,
                      "after_external_censor": k} for rid, tr, n, ret, k in
                     zip(run_ids, trs, counts, retained_counts, kept)],
            "template_sha256": digest, "condition_labels": labels,
            "contrast_labels": {c["id"]: "glt_" + c["id"] for c in protocol["contrasts"]},
            "source_mapping": mapping, "argv": argv,
            "limitations": ["No AFNI command executed", "Header/grid checks cannot verify registration direction or quality",
                            "Motion/outlier censor, rank, estimability and final degrees of freedom not evaluated",
                            "Recipe and AFNI command require reference validation in milestone C"],
        }
        (work / "manifest.original.json").write_text(manifest_raw, encoding="utf-8")
        (work / "protocol.original.json").write_text(protocol_raw, encoding="utf-8")
        (work / "protocol.resolved.json").write_text(json.dumps({
            "recipe": RECIPE, "protocol": protocol,
            "staged_timing_origin": "retained", "staged_external_censor_origin":
                "retained" if "censor" in stage else None,
            "staged_inputs": stage, "afni_argv": argv,
        }, indent=2) + "\n", encoding="utf-8")
        (work / "preflight.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        # The plan uses only paths relative to this directory; publish only complete preflights.
        require(not destination.exists() and not destination.is_symlink(), "Destination appeared during preflight")
        work.rename(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collection", type=Path)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        report = preflight(args.collection, args.protocol, args.destination)
    except (InputError, OSError, ValueError, nib.filebasedimages.ImageFileError,
            nib.spatialimages.HeaderDataError, OverflowError) as exc:
        print(f"AFNI task preflight: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
