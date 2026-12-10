# CBRAIN AFNI tools

These Boutiques descriptors expose a set of participant-level AFNI operations.
Each descriptor declares its inputs and outputs, and runs in a shared AFNI image.
The descriptors use the image digest tested with AFNI 26.3.16. Verify the actual image
in the Bourreau's ToolConfig, which can override the descriptor's image.

| Tool | Input | Output |
| --- | --- | --- |
| AFNI DICOM Convert | A participant's DICOM FileCollection | NIfTI series, sidecars, and conversion log |
| AFNI Volume Info | A 3D or 4D NIfTI | AFNI header and geometry report |
| AFNI Temporal SNR | A 4D BOLD NIfTI | Undetrended voxelwise temporal SNR map |
| AFNI Anatomical Warp | A native-space 3D T1-weighted NIfTI and an SSW template | Skull-stripped anatomy, affine and nonlinear transforms, warped anatomy, registration QC and log |
| AFNI Resting State | A native-space T1 and ordered single-echo BOLD NIfTIs | Native-space residual time series, censoring and nuisance regressors, HTML QC, generated script and log |
| AFNI ROI Summary | A NIfTI and 3D integer label mask on the same grid | Per-volume ROI means and voxel counts |
| AFNI Task fMRI | One prepared three-run participant collection | First-level statistics, HTML QC, generated script and log |

Use Volume Info to check series dimensions before deciding which scans are T1
or BOLD. Acquisition labels and timing must come from the study metadata.
Temporal SNR describes the input series and can be run before or after
preprocessing. The ROI tool expects masks to have been aligned and resampled
to the input grid by the caller. DICOM conversion retains image data and can
retain identifying information in images or logs even with anonymized sidecars.

The resting-state recipe is a native-space starting point with slice timing,
alignment, motion correction, censoring and motion regression. Set the initial
volume count from the acquisition. Confirm slice timing metadata before using
the result scientifically. Treat spatial normalization, tissue regressors, global signal regression,
band-pass filtering and connectivity estimation as separate study-specific
choices. The anatomical warp task supplies standard-space transforms for
recipes that use them. To feed its outputs into AFNI Task fMRI,
assemble the prepared collection below, preserving the required filenames and
the matching template. If AFNI writes compressed anatomical files, convert
them to the `.nii` filenames required by the task draft. Site-specific alignment,
event timing and censor-file creation still need a confirmed recipe.

### Anatomical registration troubleshooting

The default affine cost is AFNI's `lpa+ZZ`. A center-of-mass warning reports
the estimated offset before fitting. The coarse affine search can take a
substantial part of the job. Inspect the starting alignment QC and job log
before retrying. AFNI documents `lpa` as a faster choice for T1 inputs with
good initial overlap and similar contrast. Changing the affine cost can
change the registration. Inspect the final skull strip and template overlap
before reusing the transforms.

If the nonlinear stage ends with `Killed`, inspect the Slurm job and the
compute node's kernel log for an out-of-memory event. A public-data test on
the local 2 GiB Slurm node was killed during `3dQwarp` after affine
registration completed. Give the compute node and job enough RAM for the
nonlinear work and concurrent jobs. An affine cost change alone does not
address an out-of-memory failure.

The Anatomical Warp and Task fMRI descriptors both declare
`"suggested-resources": { "ram": 8 }` as the memory hint for the public FT
handoff example. The hint is expressed in GB in the Boutiques schema.
The local run uses an 8 GiB compute VM. Configure memory separately in the
Bourreau and scheduler if the deployment needs to enforce an allocation.

Public examples and program references:

- [AFNI_data6 training datasets](https://afni.nimh.nih.gov/pub/dist/edu/data/CD.expanded/AFNI_data6/)
- [AFNI processing examples](https://afni.nimh.nih.gov/pub/dist/doc/htmldoc/programs/alpha/afni_proc.py_sphx.html)
- [sswarper2](https://afni.nimh.nih.gov/pub/dist/doc/program_help/sswarper2.html)
- [DICOM conversion](https://afni.nimh.nih.gov/pub/dist/doc/program_help/dcm2niix_afni.html)
- [ROI analysis](https://afni.nimh.nih.gov/pub/dist/doc/htmldoc/tutorials/rois_corr_vis/afni11_roi_cmds.html)

## AFNI Task fMRI

This draft runs a fixed, single-participant protocol with three ordered EPI
runs and five task conditions. Review the model and input contract against
the study protocol before using the task for a new dataset.

### Prepared participant collection

Select one CBRAIN FileCollection and enter its participant ID. For participant
`demo01`, the collection root must have this layout.

```text
demo01.DD1_shft+orig.HEAD
demo01.DD1_shft+orig.BRIK
demo01.DD2_shft+orig.HEAD
demo01.DD2_shft+orig.BRIK
demo01.DD3_shft+orig.HEAD
demo01.DD3_shft+orig.BRIK
demo01.T1_shft+orig.HEAD
demo01.T1_shft+orig.BRIK
anatSS.demo01.nii
anatQQ.demo01.nii
anatQQ.demo01.aff12.1D
anatQQ.demo01_WARP.nii
TT_N27_SSW.nii.gz
healthii_dd_dummyCensor.1D
stim_times/demo01.Impulsive_local.txt
stim_times/demo01.Restrained_local.txt
stim_times/demo01.Control_local.txt
stim_times/demo01.Invalid_local.txt
stim_times/demo01.Missing_local.txt
```

Compressed `.BRIK.gz` files are also accepted. Include a timing file for every
condition, including any condition without events, using the lab's AFNI timing
conventions. Launch each attempt in a fresh task directory. The wrapper writes
the results directory, generated script, and log there. The saved script refers
to the staged inputs in that directory. The results collection contains the
participant's QC directory and its assets.

### Public FT handoff example

Run Anatomical Warp on the AFNI_data6 FT T1 with the TT_N27 SSW template. Copy
its saved `anatSS`, `anatQQ`, affine and nonlinear warp files into a prepared
participant collection, keeping the subject ID and template consistent.
Use the FT tutorial's three EPI runs for the DD input slots. The DD filenames
are aliases for this example; the source runs retain their geometry.

For a test of the existing task recipe, use the tutorial's 20-second visual
and auditory blocks in the Impulsive and Restrained slots, respectively. The
other three slots can use AFNI's married negative-onset sentinel (`-1:20` on
the first row and `*` on subsequent rows). The tutorial discards two 2-second
volumes per run. For this uncropped input contract, shift its local times
forward four seconds and censor those first two volumes in each run. The
condition names and AM1 / dmBLOCK model still belong to the existing draft
recipe. Compare the handoff outputs and review QC before drawing any
scientific conclusions from the fixture.

[AFNI FT tutorial command](https://afni.nimh.nih.gov/pub/dist/edu/data/CD.expanded/AFNI_data6/FT_analysis/s05.ap.uber)

## Test deployment

Validate the descriptor with `bosh validate` and preview its command with
`bosh exec simulate -i invoke.json boutiques_descriptors/afni_task_fmri_0_1_0.json`.
For example, an invocation can map `subject_id` to `"demo01"` and
`prepared_inputs` to the path to the prepared collection.

On a test CBRAIN installation, install the plugin and restart Portal and
Bourreau. Check that the ToolConfig uses Singularity/Apptainer and that
`container_mnt/` is mounted at `/afni-wrapper`. Set existing ToolConfigs to
the descriptor's pinned image or an equivalent verified SIF. Verify
`singularity exec` can run AFNI and generate basic HTML QC.

The resting-state descriptor uses a Boutiques file-list input for ordered
BOLD runs. It requires the corresponding CBRAIN Bourreau fix that stages
each selected file in a Boutiques list before job submission. On a worker
without that fix, a normal list of BOLD files can fail during setup.

## Confirm before a study pilot

- Confirm the AFNI version, template, run order, and upstream preparation.
- Confirm the timing and censor-file conventions, the regression model, and
  the `-allzero_OK` and `-GOFORIT 11` settings for the study.
- Compare a representative participant's design matrix, censor vector,
  statistics, and QC with the study's reference run.
