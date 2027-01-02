#!/bin/bash
# Alten Stand für den Update-Test aufheben: Alle 60 Tage wird aus dem bisherigen Nightly-Release (ISO des letzten Laufs)
# das Release »altstand« bzw. »altstand-desktop«. Von ihm aus prüft vm-tests.yml das Update auf testing.
# Aufruf in bootstrap.yml, bevor das neue ISO das Nightly-Release ersetzt (braucht gh und GITHUB_REPOSITORY).
#
#   tools/altstand.sh source-nightly altstand "Alter Stand für den Update-Test"
set -euo pipefail
nightly=$1 alt=$2 titel=$3 repo=$GITHUB_REPOSITORY
seit=$(gh api "repos/$repo/releases/tags/$alt" -q .published_at 2>/dev/null) || seit=
if [ -n "$seit" ] && [ "$(date -d "$seit" +%s)" -ge "$(date -d '60 days ago' +%s)" ]; then exit 0; fi
gh release view "$nightly" --repo "$repo" >/dev/null 2>&1 || exit 0
[ -z "$seit" ] || gh release delete "$alt" --repo "$repo" --yes --cleanup-tag
gh release edit "$nightly" --repo "$repo" --tag "$alt" --title "$titel"
gh api -X DELETE "repos/$repo/git/refs/tags/$nightly" || true
