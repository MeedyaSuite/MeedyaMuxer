#!/bin/zsh
# Collects the licence and notice files of every open-source Rust library that the analysis summary helper
# (meedya-analysis-block, D-389) is built with, so the app can carry them (the MIT licence asks for its notice in every
# copy; D-409, #571).
#
# Use:  tools/make_helper_notices.zsh <MeedyaSuite-core clone folder> <output folder>
# Optional: MEEDYA_HELPER_PACKAGE names the Cargo package (default meedya-analysis-block).
#
# Only libraries built for this Mac (the CPU from uname -m) are listed.
# It only READS the clone (cargo metadata runs with --offline and the clone's own lock file, and a clone with no lock file
# is refused so that nothing is written into it). It writes only into the output folder: one folder per library, named
# <name>-<version>, holding that library's LICENSE*, COPYING* and NOTICE* files, plus LIBRARIES.txt (name, version, licence).
# A library that has no licence file at all stops the run, because shipping the helper without it would break its licence.
set -euo pipefail
if (( $# != 2 )); then
    print -u2 'Usage: tools/make_helper_notices.zsh <MeedyaSuite-core clone folder> <output folder>'
    exit 2
fi
clone=$1
output=$2
package=${MEEDYA_HELPER_PACKAGE:-meedya-analysis-block}
if [[ ! -f "$clone/Cargo.toml" ]]; then
    print -u2 "No Cargo.toml in $clone."
    exit 1
fi
if [[ ! -f "$clone/Cargo.lock" ]]; then
    print -u2 "No Cargo.lock in $clone. Refusing to run, because cargo would have to write one into the clone."
    exit 1
fi
if [[ -e "$output" && -n "$(ls -A "$output" 2>/dev/null)" ]]; then
    print -u2 "The output folder $output is not empty. Give an empty or new folder."
    exit 1
fi
mkdir -p "$output"
# Rust names the Apple Silicon CPU aarch64, and uname -m names it arm64.
rust_target=$([[ "$(uname -m)" == arm64 ]] && print aarch64-apple-darwin || print x86_64-apple-darwin)
metadata_file=$(mktemp)
trap 'rm -f "$metadata_file"' EXIT
cargo metadata --format-version 1 --offline --locked --filter-platform "$rust_target" --manifest-path "$clone/Cargo.toml" > "$metadata_file"
# The python3 part reads the metadata, walks the helper's own dependencies (not the rest of the workspace) and copies files.
/usr/bin/python3 - "$metadata_file" "$package" "$output" <<'PY'
import json, os, shutil, sys, fnmatch
metadata_path, package, output = sys.argv[1:4]
with open(metadata_path, encoding='utf-8') as handle:
    data = json.load(handle)
packages = {p['id']: p for p in data['packages']}
nodes = {n['id']: n for n in data['resolve']['nodes']}
roots = [p['id'] for p in data['packages'] if p['name'] == package]
if not roots:
    sys.exit('The package ' + package + ' is not in this clone.')
# Walk every library the helper depends on (normal and build dependencies, not development-only ones).
seen, todo = set(), [roots[0]]
while todo:
    current = todo.pop()
    if current in seen:
        continue
    seen.add(current)
    for dep in nodes[current]['deps']:
        kinds = [k.get('kind') for k in dep.get('dep_kinds', [])]
        if kinds and all(kind == 'dev' for kind in kinds):
            continue
        todo.append(dep['pkg'])
workspace = set(data.get('workspace_members', []))
patterns = ('LICENSE*', 'LICENCE*', 'COPYING*', 'NOTICE*', 'UNLICENSE*')
lines, missing = [], []
for package_id in sorted(seen, key=lambda i: (packages[i]['name'], packages[i]['version'])):
    if package_id in workspace:
        continue  # our own code (MWBM Partners), not a third-party library
    info = packages[package_id]
    folder = os.path.join(output, info['name'] + '-' + info['version'])
    source = os.path.dirname(info['manifest_path'])
    copied = 0
    for entry in sorted(os.listdir(source)):
        if os.path.isfile(os.path.join(source, entry)) and any(fnmatch.fnmatch(entry.upper(), p) for p in patterns):
            os.makedirs(folder, exist_ok=True)
            shutil.copyfile(os.path.join(source, entry), os.path.join(folder, entry))
            copied += 1
    licence = info.get('license') or info.get('license_file') or 'not stated'
    lines.append('%s %s  %s' % (info['name'], info['version'], licence))
    if copied == 0:
        missing.append(info['name'] + ' ' + info['version'])
with open(os.path.join(output, 'LIBRARIES.txt'), 'w', encoding='utf-8') as handle:
    handle.write('Open-source libraries inside the analysis summary helper (name, version, licence)\n\n')
    handle.write('\n'.join(lines) + '\n')
if missing:
    sys.exit('No licence file found for: ' + ', '.join(missing) + '. Do not bundle the helper until each has its notice.')
print('Wrote notices for %d libraries into %s' % (len(lines), output))
PY
