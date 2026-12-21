#!/usr/bin/env bash
set -euo pipefail

die() { printf 'AFNI DICOM Convert: %s\n' "$*" >&2; exit 1; }

[[ $# -eq 1 && -d $1 ]] || die "Select a prepared DICOM directory"
results=afni-converted
log=afni-dicom-convert.log
[[ ! -e $log && ! -L $log ]] || die "Conversion log already exists. Use a fresh job directory."
mkdir "$results"

if ! dcm2niix_afni -b y -ba y -z y -f 'series-%s' -o "$results" "$(realpath -- "$1")" > "$log" 2>&1; then
    tail -n 25 "$log" >&2
    die "DICOM conversion failed. See $log."
fi
shopt -s nullglob
volumes=("$results"/*.nii.gz)
(( ${#volumes[@]} > 0 )) || die "No NIfTI files were produced. See $log."
for volume in "${volumes[@]}"; do
    3dinfo "$volume" >> "$log" 2>&1 || die "Unreadable NIfTI: $volume"
done
