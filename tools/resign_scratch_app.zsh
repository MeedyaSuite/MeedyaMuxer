#!/bin/zsh
# Re-sign a scratch copy of an app: every nested program and library, then each add-on (.appex) with ITS OWN entitlements, then the app (D-443).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Usage: tools/resign_scratch_app.zsh --app APP --identity ID --app-entitlements FILE --addon-entitlements FILE [--codesign PATH] [--file PATH] [--no-timestamp]
#
# Why it exists: re-signing every program separately with no entitlements strips the sandbox from the Live Activity add-on, and macOS would very
# likely refuse to load a non-sandboxed extension (notarisation does not notice). So the add-on's program is left out of the program loop and the
# add-on bundle is signed with its entitlements file before the app is. --no-timestamp is for tests that sign ad hoc (no network).

# -e stops at the first failure and -u makes an unset variable an error.
set -eu
# A pipeline fails if any command in it fails.
setopt pipefail
# Defaults: the real tools, a secure timestamp.
codesign=/usr/bin/codesign file=/usr/bin/file timestamp=(--timestamp)
# Values to be read from the arguments.
app="" identity="" app_ent="" addon_ent=""
# Read the options.
while (( $# )); do
    # Look at the next argument.
    case "$1" in
        --app) app=$2; shift 2 ;;
        --identity) identity=$2; shift 2 ;;
        --app-entitlements) app_ent=$2; shift 2 ;;
        --addon-entitlements) addon_ent=$2; shift 2 ;;
        --codesign) codesign=$2; shift 2 ;;
        --file) file=$2; shift 2 ;;
        --no-timestamp) timestamp=(); shift ;;
        *) print -u2 "Usage: resign_scratch_app.zsh --app APP --identity ID --app-entitlements FILE --addon-entitlements FILE"; exit 2 ;;
    esac
done
# All four values are needed.
[[ -n "$app" && -n "$identity" && -n "$app_ent" && -n "$addon_ent" ]] || { print -u2 "Missing option."; exit 2; }
# The signing words, as BuildApp.command uses for a release build.
sign=("$codesign" --force --options runtime "${timestamp[@]}" --sign "$identity")
# Collect the Mach-O programs and libraries, leaving out anything inside an add-on (its bundle is signed as a whole below).
macho=()
# find -print0 handles spaces in names; each file is tested with file -b.
while IFS= read -r -d '' item; do
    # Mach-O programs and libraries only.
    if "$file" -b "$item" | /usr/bin/grep -q 'Mach-O'; then macho+=("$item"); fi
done < <(/usr/bin/find "$app" -type f -not -path '*.appex/*' -print0)
# Sort by the number of slashes, deepest first (the depth and a tab go in front, then are cut off again).
sorted=(${(f)"$(for item in $macho; do print -r -- "${#${(s:/:)item}}"$'\t'"$item"; done | /usr/bin/sort -rn | /usr/bin/cut -f2-)"})
# Sign each one.
for item in $sorted; do [[ -n "$item" ]] && "${sign[@]}" "$item"; done
# Say how many.
print -r -- "   Signed ${#sorted} program(s) and library file(s)."
# Each add-on bundle, with its own entitlements (the sandbox), before the app is signed.
addons=0
# Add-ons sit in Contents/PlugIns.
while IFS= read -r -d '' appex; do
    # Sign the bundle, which signs its program too.
    "${sign[@]}" --entitlements "$addon_ent" "$appex"
    # Count it.
    addons=$((addons + 1))
done < <(/usr/bin/find "$app" -type d -name '*.appex' -print0)
# Say how many.
print -r -- "   Signed $addons add-on(s) with their own entitlements."
# Then the app itself, with its entitlements.
"${sign[@]}" --entitlements "$app_ent" "$app"
