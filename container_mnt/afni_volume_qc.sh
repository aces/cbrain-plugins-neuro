#!/usr/bin/env bash
set -euo pipefail

die() { printf 'AFNI volume QC: %s\n' "$*" >&2; exit 1; }

[[ $# -ge 2 && $# -le 3 ]] || die "Usage: $0 info|tsnr VOLUME or $0 roi VOLUME MASK"
mode=$1
volume=$2
staging=$(mktemp -d ./afni-volume.XXXXXX)
trap 'rm -f -- "$staging"/{volume,mask}.nii{,.gz}; rmdir -- "$staging"' EXIT

stage_nifti() {
    local file=$1 name=$2 suffix
    [[ -s $file ]] || die "Missing NIfTI file: $file"
    case $file in
        *.nii.gz) suffix=nii.gz ;;
        *.nii) suffix=nii ;;
        *) die "Expected a .nii or .nii.gz input: $file" ;;
    esac
    ln -s -- "$(realpath -- "$file")" "$staging/$name.$suffix"
    printf '%s\n' "$staging/$name.$suffix"
}
volume=$(stage_nifti "$volume" volume)

case $mode in
    info)
        3dinfo "$volume" > afni-volume-info.txt
        test -s afni-volume-info.txt
        ;;
    tsnr)
        nt=$(3dinfo -nt "$volume")
        [[ $nt =~ ^[0-9]+$ && $nt -gt 1 ]] ||
            { echo "Temporal SNR requires more than one time point" >&2; exit 1; }
        3dTstat -tsnr -prefix afni-tsnr.nii.gz "$volume"
        test -s afni-tsnr.nii.gz
        ;;
    roi)
        [[ $# -eq 3 ]] || die "ROI summary requires a label mask"
        mask=$(stage_nifti "$3" mask)
        [[ $(3dinfo -nv "$mask") == 1 ]] || die "Expected a 3D label mask"
        grid=$(3dinfo -same_grid "$volume" "$mask")
        [[ ${grid//[[:space:]]/} == 11 ]] || die "Image and mask must be on the same grid"
        3dROIstats -nzvoxels -mask "$mask" "$volume" > afni-roi-summary.tsv
        awk 'NR == 1 { ok = /Mean_.*NZcount_|NZcount_.*Mean_/ } END { exit !(ok && NR > 1) }' afni-roi-summary.tsv ||
            die "No labeled ROI statistics were produced"
        ;;
    *)
        die "Unknown AFNI volume operation: $mode"
        ;;
esac
