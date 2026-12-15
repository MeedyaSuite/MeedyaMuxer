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
set -euo pipefail

# Where this script lives, and the helper that reads the pin file.
here=${0:A:h}
repo=${here:h}
helper=(/usr/bin/python3 -I "$here/tool_pins.py")

# The arguments: product, destination, optional pin file.
if (( $# < 2 )); then
    print -u2 'usage: tools/fetch_tools.zsh public|plus DESTINATION [--pins FILE]'
    exit 2
fi
product=$1
dest=$2
pins="$repo/third_party/tool-pins.json"
if [[ ${3:-} == --pins ]]; then
    pins=${4:?--pins needs a file}
fi
base=${MEEDYA_TOOLS_BASE_URL:-https://github.com}

# The pin list, checked as a whole. A placeholder anywhere refuses the whole product.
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
work=$(/usr/bin/mktemp -d)
trap '/bin/rm -rf -- "$work"' EXIT
# Everything is built up here first and only copied to the destination at the end (all or nothing).
stage="$work/stage"
/bin/mkdir -p "$stage"

while IFS=$'\t' read -r name pin_repo tag asset sha binary install notices; do
    print "Fetching $name ($tag)…"
    folder="$work/$name"
    /bin/mkdir -p "$folder/unpacked"
    file="$folder/$asset"
    if [[ $product == public ]]; then
        # Public releases need no sign-in.
        /usr/bin/curl --fail --silent --show-error --location --max-time 600 -o "$file" "$base/$pin_repo/releases/download/$tag/$asset"
    else
        # The private release: `gh` signs in by itself; a missing gh stops the run.
        command -v gh >/dev/null || { print -u2 "The Plus tools need the gh program (signed in by you)."; exit 1; }
        gh release download "$tag" --repo "$pin_repo" --pattern "$asset" --dir "$folder"
    fi
    # The checksum of the download must be the pinned one.
    actual=$(/usr/bin/shasum -a 256 "$file" | /usr/bin/awk '{print $1}')
    if [[ $actual != $sha ]]; then
        print -u2 "REFUSED $name: the download's SHA-256 is $actual but the pin says $sha."
        exit 1
    fi
    # Unpack into the scratch folder (tar refuses paths that climb out by default on macOS bsdtar).
    /usr/bin/tar -xf "$file" -C "$folder/unpacked"
    found=$(/usr/bin/find "$folder/unpacked" -type f -name "$binary" | /usr/bin/head -n 1)
    if [[ -z $found ]]; then
        print -u2 "REFUSED $name: '$binary' is not inside $asset."
        exit 1
    fi
    # The notices (a folder named notices/ inside the archive), when it has them.
    notes=$(/usr/bin/find "$folder/unpacked" -type d -name notices | /usr/bin/head -n 1)
    # The public build refuses FDK AAC code in ANY file it would install, whatever the name or pin says: the program and the whole notices folder (a link counts as a refusal).
    "${helper[@]}" scan "$product" "$found" ${notes:+"$notes"} || exit 1
    # Put the program and notices in the scratch stage.
    /bin/mkdir -p "$stage/${install:h}"
    /bin/cp "$found" "$stage/$install"
    /bin/chmod 755 "$stage/$install"
    if [[ -n $notes ]]; then
        /bin/mkdir -p "$stage/Contents/Resources/$notices"
        /bin/cp -R "$notes"/. "$stage/Contents/Resources/$notices"/
    else
        print -u2 "Note: $name has no notices folder in $asset; its Credits entry needs one before a release (D-409)."
    fi
    print "  $name: SHA-256 matched and installed at $install"
done <<< "$list"
# Every tool succeeded: only now is anything put in the destination.
/bin/mkdir -p "$dest"
/bin/cp -R "$stage"/. "$dest"/
print "Fetched the $product tools into $dest."
