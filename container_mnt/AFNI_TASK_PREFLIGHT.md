# AFNI task-fMRI generalization (issue #407, milestone B)

Development-only preflight for the proposed **prepared_standard_block_v0.1**
recipe. This is not a Boutiques descriptor, does not launch AFNI, and does
not change the legacy AFNI Task fMRI descriptor or wrapper from #404.

## Run locally

Use Python 3.11+ in a virtual environment. From `container_mnt`:

```sh
python -m pip install -r afni_task_preflight_requirements.txt
python -m unittest -v test_afni_task_preflight
python afni_task_preflight.py /path/to/collection /path/to/protocol.json ./preview
```

The destination's parent must exist and the destination must not. Keep a
participant collection immutable during preflight. Inputs are copied into a
temporary staging directory, then published to the fresh destination only
after validation succeeds. The result contains original documents, the
resolved protocol, normalized inputs, and `preflight.json` with ordered run
metadata, source-to-staged mappings, condition and contrast label mappings,
and an AFNI argv array relative to the preview directory. **Do not run the
compiled command for production analysis** until milestone C compares it
with the independent AFNI reference. The target image is AFNI 26.3.16; its
Python dependencies and actual AFNI invocation have not been verified yet.

## Contracts

- `afni_task_manifest.schema.json`: root `manifest.json` inside one participant
  collection; the ordered run array, anatomy, prepared standard-space
  handoff, timing map and optional external censor file.
- `afni_task_protocol.schema.json`: reusable model and processing parameters;
  exact template SHA-256. Unknown keys and duplicate JSON keys are rejected.
- Four example documents are **illustrative only**, including the all-zero
  template digest placeholder. Event examples are schema-valid but explicitly
  rejected by milestone B; only fixed-duration BLOCK is compiled.
- The current preflight supports NIfTI images only, including compressed
  NIfTI, plus a text 3x4 affine. AFNI dataset pairs and alternate warp
  representations are deferred. Geometry requires explicit qform or sform
  and millimetres; image header/grid checks do not establish registration
  direction, skull-strip quality, transform correctness or full voxel-data
  integrity. Template and warped anatomy must share the warp grid.
- Timing is one local-time row per run, with strictly ordered, unique
  nonnegative onsets or a lone asterisk. For acquired-origin timing the
  discard offset is subtracted once. Events outside the retained acquisition
  are rejected. Censor is a concatenated binary vector, trimmed separately
  for each run if acquired-origin. No motion or outlier censor is calculated
  by this tool; AFNI must combine them at execution.
- Slice timing uses header timing targeted to the start of the TR, or is
  explicitly omitted. Missing or unsupported timing metadata fails. Verify
  that AFNI interprets the header consistently with nibabel in milestone C.
- Generated condition/contrast labels are prefixed with `cond_`/`glt_` to
  avoid collisions with reserved text. The original IDs remain in the report.
  No arbitrary AFNI options; no all-zero/rank override flags.

## Candidate prepared-standard recipe

Based on the prepared-input #404 warp handoff, with skull-stripped anatomy
and no unskullstripped follower requirement. Explicit alignment cost nmi,
local EPI unifization, flip check, giant move, minimum-outlier reference,
EPI-to-anatomy and nonlinear template warp, anatomy masking, optional
smoothing, scaling, OLS regression, explicit stimulus times and contrasts,
motion regressors, optional motion/outlier/external censor, basic HTML QC
and no cluster simulation. Slice interpolation is quintic when enabled;
other unspecified AFNI defaults are tied to the target pinned image and
must be recorded/confirmed before a descriptor is released. The nuisance
model uses AFNI's automatic polynomial order if requested.

Preflight validates only necessary lower bounds on retained observations.
Actual censor combination, design-matrix rank, contrast estimability,
scientific agreement, final degrees of freedom and QC must be evaluated
after script generation/execution in milestone C. No success claim for
the generated command or scientific processing is made by this milestone.

References: [afni_proc.py](https://afni.nimh.nih.gov/pub/dist/doc/program_help/afni_proc.py.html),
[3dDeconvolve](https://afni.nimh.nih.gov/pub/dist/doc/program_help/3dDeconvolve.html).
