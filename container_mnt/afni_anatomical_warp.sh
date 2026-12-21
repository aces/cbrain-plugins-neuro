#!/usr/bin/env bash
set -euo pipefail

die() { printf 'AFNI Anatomical Warp: %s\n' "$*" >&2; exit 1; }

[[ $# -eq 3 || $# -eq 4 ]] || die "Usage: $0 SUBJECT_ID ANATOMY SSW_TEMPLATE [AFFINE_COST]"
subject=$1
anat=$2
template=$3
affine_cost=${4:-lpa+ZZ}
case $affine_cost in
    lpa+ZZ|lpa|nmi) ;;
    *) die "Unsupported affine alignment cost: $affine_cost" ;;
esac
[[ $subject =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || die "Invalid participant ID"
[[ -s $anat && ( $anat == *.nii || $anat == *.nii.gz ) ]] || die "Expected an anatomical NIfTI"
case $template in
    MNI152_2009_template_SSW.nii.gz|TT_N27_SSW.nii.gz) ;;
    *) die "Unsupported SSW template" ;;
esac
template_dir=$(@FindAfniDsetPath "$template")
[[ -n $template_dir && -s $template_dir/$template ]] || die "SSW template unavailable"

results="$subject.ssw"
log="$subject.ssw.log"
[[ ! -e $results && ! -L $results && ! -e $log && ! -L $log ]] || die "Use a fresh job directory"
suffix=nii
[[ $anat != *.nii.gz ]] || suffix=nii.gz
mkdir -m 700 "$subject.ssw.inputs"
staged_anat="$PWD/$subject.ssw.inputs/T1.$suffix"
ln -s -- "$(realpath -- "$anat")" "$staged_anat"
[[ $(3dinfo -nv "$staged_anat") == 1 ]] || die "Expected a single 3D anatomical volume"

(
    afni -ver || exit $?
    sswarper2 -input "$staged_anat" -base "$template_dir/$template" \
        -subid "$subject" -odir "$results" -cost_aff "$affine_cost"
) > "$log" 2>&1 || {
    status=$?
    tail -n 30 "$log" >&2
    exit "$status"
}

for stem in "anatSS.$subject" "anatQQ.$subject" "anatQQ.${subject}_WARP"; do
    if [[ -s $results/$stem.nii.gz ]]; then
        dataset="$results/$stem.nii.gz"
    else
        dataset="$results/$stem.nii"
    fi
    [[ -s $dataset ]] || die "Missing $stem. See $log."
    3dinfo "$dataset" >> "$log" 2>&1 || die "Unreadable $stem. See $log."
done
[[ -s $results/anatQQ.$subject.aff12.1D ]] || die "Missing affine transform. See $log."
