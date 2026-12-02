#!/bin/zsh
# Notarise a signed MeedyaMuxer app bundle with Apple, staple the ticket and record the result (D-095).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Usage: notarize_release.zsh --bundle PATH.app --record PATH.txt
#
# Called by BuildApp.command --release after the app is signed with the Developer ID certificate. It never reads,
# prints or stores a password: Apple's own `notarytool` keeps the Apple ID and the app-specific password in a
# keychain profile that the owner stores once (see the message printed below). Exit status: 0 when the app was
# notarised and stapled, or when no profile is configured (the build then says NOT NOTARISED); 1 when Apple refused
# the app or a later check failed, so that the release build fails.
#
# Tests put stand-ins for Apple's tools in the folder named by MEEDYA_TOOL_DIR (see tests/test_notarisation.py).

set -eu
setopt pipefail

team_id=Y5XK559SV9
profile=${MEEDYA_NOTARY_PROFILE:-MWBMPartners-Notary}
bundle=""
record=""
while (( $# )); do
    case "$1" in
        --bundle) bundle=${2:?}; shift 2 ;;
        --record) record=${2:?}; shift 2 ;;
        *) print -u2 "Usage: notarize_release.zsh --bundle PATH.app --record PATH.txt"; exit 2 ;;
    esac
done
if [[ -z "$bundle" || -z "$record" || ! -d "$bundle" ]]; then
    print -u2 "Usage: notarize_release.zsh --bundle PATH.app --record PATH.txt"
    exit 2
fi

# Apple's tools, or the test stand-ins.
tool() {
    if [[ -n "${MEEDYA_TOOL_DIR:-}" ]]; then print -r -- "$MEEDYA_TOOL_DIR/$1"; else print -r -- "$2"; fi
}
xcrun=$(tool xcrun /usr/bin/xcrun)
ditto=$(tool ditto /usr/bin/ditto)
spctl=$(tool spctl /usr/sbin/spctl)
python=$(tool python3 /usr/bin/python3)

now=$(/bin/date -u +%Y-%m-%dT%H:%M:%SZ)
version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$bundle/Contents/Info.plist" 2>/dev/null || print unknown)
build=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$bundle/Contents/Info.plist" 2>/dev/null || print unknown)

write_record() {
    # status, then optional lines.
    {
        print -r -- "MeedyaMuxer $version build $build"
        print -r -- "Recorded: $now"
        print -r -- "Notarisation status: $1"
        shift
        for line in "$@"; do print -r -- "$line"; done
    } > "$record"
}

# Is the profile there? `history` only lists past submissions; its output is never shown, because it is not needed
# and the only question is whether the profile exists.
if ! "$xcrun" notarytool history --keychain-profile "$profile" >/dev/null 2>&1; then
    print -r -- "Notarisation profile \"$profile\": profile not found."
    print -r -- "NOT NOTARISED: run once: xcrun notarytool store-credentials $profile --apple-id YOUR_APPLE_ID --team-id $team_id"
    print -r -- "(it prompts for the app-specific password; nothing is stored in this repository). Then build again."
    write_record "NOT NOTARISED (profile \"$profile\" not found)" "Store the profile once with: xcrun notarytool store-credentials $profile --apple-id YOUR_APPLE_ID --team-id $team_id"
    exit 0
fi

work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/MWBMPartners-Notary.XXXXXXXX")
trap '/bin/rm -rf -- "$work"' EXIT
submission_zip="$work/MeedyaMuxer-notarisation.zip"
"$ditto" -c -k --keepParent "$bundle" "$submission_zip"

print -r -- "Submitting to Apple for notarisation (this can take several minutes)..."
result="$work/submit.json"
"$xcrun" notarytool submit "$submission_zip" --keychain-profile "$profile" --wait --timeout 1800 \
    --output-format json > "$result" || true
submission_id=$("$python" -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id",""))' "$result" 2>/dev/null || true)
outcome=$("$python" -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status",""))' "$result" 2>/dev/null || true)
print -r -- "Submission ID: ${submission_id:-unknown}   Status: ${outcome:-unknown}"

if [[ "$outcome" != Accepted ]]; then
    print -u2 -r -- "Apple did not accept the app (status: ${outcome:-unknown}). Reasons from Apple's log:"
    if [[ -n "$submission_id" ]]; then
        "$xcrun" notarytool log "$submission_id" --keychain-profile "$profile" 2>&1 \
            | "$python" -I -c '
import json, sys
text = sys.stdin.read()
try:
    log = json.loads(text)
except ValueError:
    print(text.strip())
    raise SystemExit
issues = log.get("issues") or []
for issue in issues:
    print("- {}: {} ({})".format(issue.get("severity", "issue"), issue.get("message", ""), issue.get("path", "")))
if not issues:
    print(log.get("statusSummary", "No reasons were given."))
' >&2 || true
    fi
    write_record "NOT NOTARISED (Apple status ${outcome:-unknown})" "Submission ID: ${submission_id:-unknown}"
    exit 1
fi

"$xcrun" stapler staple "$bundle"
"$xcrun" stapler validate "$bundle"
# Gatekeeper must now accept the app as notarised, without asking Apple.
assessment=$("$spctl" --assess --type execute -vv "$bundle" 2>&1 || true)
print -r -- "$assessment"
if [[ "$assessment" != *accepted* || "$assessment" != *"source=Notarized Developer ID"* ]]; then
    print -u2 -r -- "Gatekeeper did not report \"accepted source=Notarized Developer ID\" for the stapled app."
    write_record "NOT VERIFIED (stapled, but Gatekeeper did not accept it as notarised)" "Submission ID: $submission_id" "spctl: ${assessment//$'\n'/ | }"
    exit 1
fi
spctl_line=${${(f)assessment}[(r)*source=*]}
write_record "Accepted, stapled and checked by Gatekeeper" "Submission ID: $submission_id" "spctl: $spctl_line"
print -r -- "Notarised and stapled. Submission ID $submission_id."
