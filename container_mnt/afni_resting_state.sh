#!/usr/bin/env bash
set -euo pipefail

die() { printf 'AFNI Resting State: %s\n' "$*" >&2; exit 1; }

[[ $# -ge 4 ]] || die "Usage: $0 SUBJECT_ID ANATOMY DISCARD_TRS RUN [RUN ...]"
subject=$1
anat=$2
discard=$3
shift 3
[[ $subject =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || die "Invalid participant ID"
[[ $discard =~ ^(0|[1-9][0-9]{0,8})$ ]] || die "Discarded volumes must be a nonnegative integer"

script="proc.$subject.rest"
results="$subject.rest"
log="output.proc.$subject.rest"
staging="$subject.rest.inputs"
for path in "$script" "$results" "$log" "$staging"; do
    [[ ! -e $path && ! -L $path ]] || die "Path already exists: $path. Use a fresh job directory."
done
mkdir -m 700 "$staging"

stage_nifti() {
    local source=$1 prefix=$2 extension
    [[ -s $source ]] || die "Missing NIfTI input: $source"
    case $source in
        *.nii.gz) extension=nii.gz ;;
        *.nii) extension=nii ;;
        *) die "Expected a .nii or .nii.gz input: $source" ;;
    esac
    ln -s -- "$(realpath -- "$source")" "$prefix.$extension"
    printf '%s\n' "$prefix.$extension"
}

anat=$(stage_nifti "$anat" "$staging/T1")
[[ $(3dinfo -nv "$anat") == 1 ]] || die "Expected a single 3D anatomical volume"
runs=()
for run; do
    path=$(stage_nifti "$run" "$staging/run-$((${#runs[@]} + 1))")
    nt=$(3dinfo -nt "$path")
    [[ $nt =~ ^[0-9]+$ && $((nt - discard)) -gt 1 ]] ||
        die "Run $run has too few volumes after discarding $discard"
    runs+=("$path")
done

(
    afni -ver || exit $?
    afni_proc.py -subj_id "$subject" -script "$script" -out_dir "$results" \
        -dsets "${runs[@]}" -copy_anat "$anat" \
        -blocks despike tshift align volreg mask scale regress \
        -tcat_remove_first_trs "$discard" \
        -align_unifize_epi local -align_opts_aea -cost lpc+ZZ -giant_move -check_flip \
        -volreg_align_to MIN_OUTLIER -volreg_align_e2a \
        -regress_apply_mot_types demean deriv -regress_motion_per_run \
        -regress_censor_motion 0.3 -regress_censor_outliers 0.05 \
        -regress_run_clustsim no -html_review_style basic || exit $?
    tcsh -xef "./$script"
) > "$log" 2>&1 || {
    status=$?
    tail -n 30 "$log" >&2
    exit "$status"
}

[[ -s $results/QC_$subject/index.html ]] || die "Missing AFNI HTML QC. See $log."
residuals="$results/errts.$subject.tproject+orig.HEAD"
[[ -s $residuals ]] || die "Missing nuisance-regressed time series. See $log."
3dinfo "$residuals" >> "$log" 2>&1 || die "Unreadable residual time series. See $log."
