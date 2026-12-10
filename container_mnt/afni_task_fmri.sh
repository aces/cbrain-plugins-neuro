#!/usr/bin/env bash
set -euo pipefail

die() {
    printf 'AFNI Task fMRI: %s\n' "$*" >&2
    exit 1
}

[[ $# -eq 2 ]] || die "Usage: $0 SUBJECT_ID PREPARED_INPUT_COLLECTION"
subject_id=$1
[[ $subject_id =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || die "Invalid participant ID: $subject_id"
[[ -d $2 ]] || die "Expected a prepared input collection: $2"
collection=$(cd -- "$2" && pwd -P)

script="proc.$subject_id"
results="$subject_id.results"
log="output.proc.$subject_id"
inputs="afni-inputs.$subject_id"
for path in "$script" "$results" "$log" "$inputs"; do
    [[ ! -e $path && ! -L $path ]] || die "Path already exists: $path. Use a fresh job directory."
done

require_file() {
    [[ -f $collection/$1 && -r $collection/$1 && -s $collection/$1 ]] || die "Missing or empty input: $1"
}

require_afni_pair() {
    require_file "$1.HEAD"
    if [[ -e $collection/$1.BRIK ]]; then
        require_file "$1.BRIK"
    else
        require_file "$1.BRIK.gz"
    fi
}

runs=()
for run in DD1 DD2 DD3; do
    prefix="$subject_id.${run}_shft+orig"
    require_afni_pair "$prefix"
    runs+=("$inputs/$prefix")
done
anat_follower="$subject_id.T1_shft+orig"
require_afni_pair "$anat_follower"

anat="anatSS.$subject_id.nii"
warps=("anatQQ.$subject_id.nii" "anatQQ.$subject_id.aff12.1D" "anatQQ.${subject_id}_WARP.nii")
template=TT_N27_SSW.nii.gz
censor=healthii_dd_dummyCensor.1D
for path in "$anat" "${warps[@]}" "$template" "$censor"; do
    require_file "$path"
done

conditions=(Impulsive Restrained Control Invalid Missing)
timing=()
for condition in "${conditions[@]}"; do
    path="stim_times/$subject_id.${condition}_local.txt"
    require_file "$path"
    timing+=("$inputs/$path")
done

# Keep paths passed to AFNI simple and leave the staged collection untouched.
ln -s -- "$collection" "$inputs"

# Generate first, then run the saved script explicitly so job failures propagate.
(
    afni -ver || exit $?
    afni_proc.py \
        -subj_id "$subject_id" -script "$script" -out_dir "$results" \
        -dsets "${runs[@]}" \
        -blocks tshift align tlrc volreg blur mask scale regress \
        -copy_anat "$inputs/$anat" -anat_has_skull no \
        -anat_follower anat_w_skull anat "$inputs/$anat_follower" \
        -align_opts_aea -cost nmi -check_flip -giant_move \
        -align_unifize_epi local \
        -volreg_align_to MIN_OUTLIER -volreg_align_e2a -volreg_tlrc_warp \
        -tlrc_base "$inputs/$template" -tlrc_NL_warp \
        -tlrc_NL_warped_dsets "$inputs/${warps[0]}" "$inputs/${warps[1]}" "$inputs/${warps[2]}" \
        -mask_epi_anat yes -blur_size 5.0 -blur_in_mask yes \
        -regress_stim_times "${timing[@]}" -regress_stim_labels "${conditions[@]}" \
        -regress_stim_types AM1 -regress_basis 'dmBLOCK(1)' \
        -regress_opts_3dD -allzero_OK -GOFORIT 11 \
        -regress_local_times -regress_motion_per_run \
        -regress_censor_extern "$inputs/$censor" \
        -regress_censor_motion 0.3 -regress_censor_outliers 0.05 \
        -regress_compute_fitts -regress_est_blur_epits -regress_est_blur_errts \
        -radial_correlate_blocks tcat volreg -html_review_style basic || exit $?
    tcsh -xef "./$script"
) > "$log" 2>&1 || {
    status=$?
    tail -n 30 "$log" >&2
    printf 'AFNI Task fMRI failed. See %s.\n' "$log" >&2
    exit "$status"
}

[[ -s $results/QC_$subject_id/index.html ]] || die "Missing AFNI HTML QC. See $log."
shopt -s nullglob
stats=("$results/stats.$subject_id"+*.HEAD "$results/stats.$subject_id".nii{,.gz})
(( ${#stats[@]} > 0 )) || die "Missing AFNI statistics dataset. See $log."
3dinfo "${stats[0]}" >> "$log" 2>&1 || die "Unreadable AFNI statistics dataset. See $log."
