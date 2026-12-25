#!/bin/zsh
# Runs BuildApp.command's real app compile (same files and flags, -O, live-activity flag) but stops at -emit-sil with the output thrown away.
# Copyright © 2026 MWBM Partners. All rights reserved.
# This runs the SIL checks (escaping captures etc.) that plain -typecheck skips. Usage: realtypecheck.zsh [repo-root]
repo=${1:-$PWD}; repo=${repo:A}
sources="$repo/src"; apple_src="$sources/apple"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/realtc.XXXXXX"); mkdir -p "$scratch/cache"; trap 'rm -rf "$scratch"' EXIT
live_app_flags=()
live_sdk=$(/usr/bin/xcrun --show-sdk-version 2>/dev/null || true)
if [[ -n "$live_sdk" && "$(printf '%s\n27.3\n' "$live_sdk" | /usr/bin/sort -V | /usr/bin/head -n 1)" == 27.3 ]]; then
  live_app_flags=(-D MEEDYA_LIVE_ACTIVITY)
fi
start=$(/usr/bin/awk '/xcrun swiftc -parse-as-library/ {s=NR} /MacOS\/MeedyaMuxer"$/ && s {print s; exit}' "$repo/BuildApp.command")
[[ -n "$start" ]] || { echo "could not find app compile"; exit 2; }
cmd=$(sed -n "$start,$((start+3))p" "$repo/BuildApp.command" | sed 's#-o "\$bundle/Contents/MacOS/MeedyaMuxer"#-emit-sil -wmo -o $scratch/out.sil#' | tr -d '\\' | tr '\n' ' ')
eval "$cmd" >/dev/null 2>"$scratch/err.txt"
rc=$?
grep -E "^/.*: error" "$scratch/err.txt" | head -40
echo "REALCHECK EXIT $rc (full diagnostics: $scratch/err.txt)"
exit $rc
