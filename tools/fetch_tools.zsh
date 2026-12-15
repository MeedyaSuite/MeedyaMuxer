#!/bin/zsh
# Fetches the pinned tools for one product from their release pages, checks each download against its pinned SHA-256 and
# puts the tools and their notices into a folder shaped like an app's Contents (D-422, D-423, D-426, issue 583).
#
#   tools/fetch_tools.zsh public|plus DESTINATION [--pins FILE]
#
# - Fails closed and all or nothing: a placeholder pin, a checksum mismatch, a missing tool or (public) FDK AAC code in ANY
#   installed file (program or notices) stops the run with a non-zero exit. Everything is first put in a scratch folder and is
#   copied into DESTINATION only when every tool succeeded, so a failure leaves DESTINATION untouched. The build then uses
#   its local copy.
# - Never reads or prints a credential. The public product uses plain curl. The Plus product comes from a private repository
#   and is downloaded with `gh release download`, which uses the owner's own GitHub sign-in without this script touching it.
# - MEEDYA_TOOLS_BASE_URL (default https://github.com) replaces the host; the tests point it at a folder with file://.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Stop on any error, unset variable or failed pipe.
set -euo pipefail

# Where this script lives, and the helper that reads the pin file.
# This script's own folder.
here=${0:A:h}
# The repository root, one folder up.
repo=${here:h}
# The Python helper (isolated mode) that reads and checks the pin file.
helper=(/usr/bin/python3 -I "$here/tool_pins.py")

# The arguments: product, destination, optional pin file.
# Fewer than two arguments is a usage mistake.
if (( $# < 2 )); then
    # Say how to call the script, on standard error.
    print -u2 'usage: tools/fetch_tools.zsh public|plus DESTINATION [--pins FILE]'
    # Exit 2 means a usage error.
    exit 2
fi
# First argument: public or plus.
product=$1
# Second argument: where the tools are installed.
dest=$2
# The default pin file.
pins="$repo/third_party/tool-pins.json"
# An optional --pins FILE replaces the default pin file.
if [[ ${3:-} == --pins ]]; then
    # Take the file name, or stop if it is missing.
    pins=${4:?--pins needs a file}
fi
# The host to download from; tests point it at a local folder.
base=${MEEDYA_TOOLS_BASE_URL:-https://github.com}

# The pin list, checked as a whole. A placeholder anywhere refuses the whole product.
# Ask the helper for one tab-separated line per tool; an unusable pin stops the run.
list=$(MEEDYA_PINS_FILE="$pins" /usr/bin/python3 -I -c '
import os, sys
sys.path.insert(0, sys.argv[1])
import tool_pins
try:
    for e in tool_pins.for_product(sys.argv[2], os.environ["MEEDYA_PINS_FILE"]):
        print("\t".join(e[f] for f in ("name", "repo", "tag", "asset", "sha256", "binary", "install", "notices_folder")))
except tool_pins.PinError as error:
    print(error, file=sys.stderr)
    sys.exit(1)
' "$here" "$product") || { print -u2 "No tools were fetched: the pins for '$product' are not usable."; exit 1; }

# Each download goes into its own new, empty folder; nothing downloaded is run.
# A new scratch folder for all downloads.
work=$(/usr/bin/mktemp -d)
# Remove the scratch folder however the script ends.
trap '/bin/rm -rf -- "$work"' EXIT
# Everything is built up here first and only copied to the destination at the end (all or nothing).
# The staging folder inside it.
stage="$work/stage"
# Create the staging folder.
/bin/mkdir -p "$stage"

# Handle one tool per line of the list.
while IFS=$'\t' read -r name pin_repo tag asset sha binary install notices; do
    # Tell the user which tool is being fetched.
    print "Fetching $name ($tag)…"
    # This tool's own folder.
    folder="$work/$name"
    # Make room for the unpacked archive.
    /bin/mkdir -p "$folder/unpacked"
    # Where the download is saved.
    file="$folder/$asset"
    # Public and Plus tools come from different places.
    if [[ $product == public ]]; then
        # Public releases need no sign-in.
        # Download the release file; --fail makes an HTTP error stop the run.
        /usr/bin/curl --fail --silent --show-error --location --max-time 600 -o "$file" "$base/$pin_repo/releases/download/$tag/$asset"
    # No notices: warn, but do not stop.
    else
        # The private release: `gh` signs in by itself; a missing gh stops the run.
        # Stop if the gh program is not installed.
        command -v gh >/dev/null || { print -u2 "The Plus tools need the gh program (signed in by you)."; exit 1; }
        # Download the private release with the owner's own sign-in.
        gh release download "$tag" --repo "$pin_repo" --pattern "$asset" --dir "$folder"
    fi
    # The checksum of the download must be the pinned one.
    # The SHA-256 of what was downloaded.
    actual=$(/usr/bin/shasum -a 256 "$file" | /usr/bin/awk '{print $1}')
    # A mismatch means the file is not the pinned one.
    if [[ $actual != $sha ]]; then
        # Say what was expected and what arrived.
        print -u2 "REFUSED $name: the download's SHA-256 is $actual but the pin says $sha."
        # Stop with an error.
        exit 1
    fi
    # Unpack into the scratch folder (tar refuses paths that climb out by default on macOS bsdtar).
    # Unpack the archive into the scratch folder.
    /usr/bin/tar -xf "$file" -C "$folder/unpacked"
    # Find the program inside the unpacked files.
    found=$(/usr/bin/find "$folder/unpacked" -type f -name "$binary" | /usr/bin/head -n 1)
    # The program must be in the archive.
    if [[ -z $found ]]; then
        # Say which program is missing.
        print -u2 "REFUSED $name: '$binary' is not inside $asset."
        # Stop with an error.
        exit 1
    fi
    # The notices (a folder named notices/ inside the archive), when it has them.
    # Find the notices folder, if the archive has one.
    notes=$(/usr/bin/find "$folder/unpacked" -type d -name notices | /usr/bin/head -n 1)
    # The public build refuses FDK AAC code in ANY file it would install, whatever the name or pin says: the program and the whole notices folder (a link counts as a refusal).
    # Scan the program and notices for FDK AAC code.
    "${helper[@]}" scan "$product" "$found" ${notes:+"$notes"} || exit 1
    # Put the program and notices in the scratch stage.
    # Make the install folder in the stage.
    /bin/mkdir -p "$stage/${install:h}"
    # Copy the program into the stage.
    /bin/cp "$found" "$stage/$install"
    # Make it runnable.
    /bin/chmod 755 "$stage/$install"
    # Copy the notices when there are some.
    if [[ -n $notes ]]; then
        # Make the notices folder in the stage.
        /bin/mkdir -p "$stage/Contents/Resources/$notices"
        # Copy the notices in.
        /bin/cp -R "$notes"/. "$stage/Contents/Resources/$notices"/
    # No notices: warn, but do not stop.
    else
        # Warn that a release needs notices.
        print -u2 "Note: $name has no notices folder in $asset; its Credits entry needs one before a release (D-409)."
    fi
    # Report success for this tool.
    print "  $name: SHA-256 matched and installed at $install"
done <<< "$list"
# Every tool succeeded: only now is anything put in the destination.
# Make the destination folder.
/bin/mkdir -p "$dest"
# Copy everything from the stage to the destination.
/bin/cp -R "$stage"/. "$dest"/
# Report that all tools are installed.
print "Fetched the $product tools into $dest."
