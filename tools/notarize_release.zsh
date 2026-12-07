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
# the app, notarytool failed for another reason, or a later check failed, so that the release build fails.
#
# Tests put stand-ins for Apple's tools in the folder named by MEEDYA_TOOL_DIR (see tests/test_notarisation.py).

# Shell options (https://zsh.sourceforge.io/Doc/Release/Options.html): -e stops the script at the first command that
# fails (except where a command is followed by `|| true` or tested by `if`), and -u makes an unset variable an error.
set -eu
# A pipeline fails if any command in it fails, not only the last one.
setopt pipefail

# Apple Developer team ID of MWBM Partners LTD (not a secret). The owner records it in the machine-wide notarisation rule A16.
team_id=Y5XK559SV9
# Name of the keychain profile that notarytool uses. MEEDYA_NOTARY_PROFILE overrides it; ${VAR:-default} means "use the default when unset or empty".
profile=${MEEDYA_NOTARY_PROFILE:-MWBMPartners-Notary}
# --bundle: the signed .app folder to notarise.
bundle=""
# --record: the text file where the outcome is written for the build notes.
record=""
# --note TEXT (may be repeated): extra lines that go into the record whatever the outcome, for example the bundled Qt Core version.
notes=()
# Read the options: (( $# )) is true while arguments remain.
while (( $# )); do
    # Look at the next argument.
    case "$1" in
        # --bundle PATH.app: remember the app folder; ${2:?} stops with an error if the value is missing; shift 2 drops both words.
        --bundle) bundle=${2:?}; shift 2 ;;
        # --record PATH.txt: remember where to write the record file.
        --record) record=${2:?}; shift 2 ;;
        # --note TEXT: remember one extra record line (the array grows by one).
        --note) notes+=("${2:?}"); shift 2 ;;
        # Any other argument: print the usage text on standard error and stop with status 2.
        *) print -u2 "Usage: notarize_release.zsh --bundle PATH.app --record PATH.txt [--note TEXT]"; exit 2 ;;
    esac
done
# Both options are required, and the bundle must be a folder; otherwise print usage to standard error and stop with status 2 (bad usage).
if [[ -z "$bundle" || -z "$record" || ! -d "$bundle" ]]; then
    # Show how to call the script.
    print -u2 "Usage: notarize_release.zsh --bundle PATH.app --record PATH.txt"
    # Status 2 means wrong usage.
    exit 2
fi

# Apple's tools, or the test stand-ins.
# Name the program to run for a tool. $1 is the tool's file name and $2 its normal full path. When the tests set
# MEEDYA_TOOL_DIR the stand-in in that folder is used, so the tests never contact Apple. Prints the path (print -r -- does
# not interpret backslashes).
tool() {
    # Print the stand-in path when the tests set MEEDYA_TOOL_DIR, otherwise the normal path.
    if [[ -n "${MEEDYA_TOOL_DIR:-}" ]]; then print -r -- "$MEEDYA_TOOL_DIR/$1"; else print -r -- "$2"; fi
}
# Apple's command-line tool launcher (it finds notarytool and stapler).
xcrun=$(tool xcrun /usr/bin/xcrun)
# ditto makes the zip that is uploaded.
ditto=$(tool ditto /usr/bin/ditto)
# spctl asks Gatekeeper whether it would run the app.
spctl=$(tool spctl /usr/sbin/spctl)
# Python, used only to read Apple's JSON replies (run with -I so no environment or local module can change it).
python=$(tool python3 /usr/bin/python3)

# Time of this run in UTC, in ISO 8601 form, for the record.
now=$(/bin/date -u +%Y-%m-%dT%H:%M:%SZ)
# Short version from the app's Info.plist; PlistBuddy prints errors to stderr, which is discarded, and "unknown" is used if it fails.
version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$bundle/Contents/Info.plist" 2>/dev/null || print unknown)
# Build number (CFBundleVersion) from the same file; the same build number appears in the tag and the DMG name (rule A18).
build=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$bundle/Contents/Info.plist" 2>/dev/null || print unknown)

# Write the record file that BuildApp.command reads and keeps beside the archive. $1 is the status sentence; any further arguments are
# extra lines. The first line says which app and build it is. The record stays on the build machine and is not published (A17).
write_record() {
    # status, then optional lines.
    # Group the prints so one redirection writes them all to the file.
    {
        # First record line: which app and build this is.
        print -r -- "MeedyaMuxer $version build $build"
        # When the record was made (UTC).
        print -r -- "Recorded: $now"
        # The notarisation status sentence passed as the first argument.
        print -r -- "Notarisation status: $1"
        # Drop $1 so "$@" holds only the extra lines.
        shift
        # One extra line per remaining argument.
        for line in "$@"; do print -r -- "$line"; done
        # Then the --note lines, so every outcome (accepted, refused, no profile, failed) carries them. They hold no credentials.
        for line in "${notes[@]}"; do print -r -- "$line"; done
    # Redirect the grouped output into the record file, replacing any older one.
    } > "$record"
}

# Is the profile there? `history` only lists past submissions. Only notarytool's own "no Keychain item for profile"
# message means the profile is not configured; any other failure (no network, an agreement to accept, a revoked
# password) stops the release build, because carrying on would say NOT NOTARISED with the wrong advice. What notarytool
# printed is read only to tell the two apart, and is never shown.
# Make a temporary file to hold notarytool's error text. mktemp creates it with unique X characters filled in and
# private permissions. The text is only inspected, never displayed, because it might name the account.
check_error=$(/usr/bin/mktemp "${TMPDIR:-/tmp}/MWBMPartners-Notary-check.XXXXXXXX")
# Try a harmless command that needs the profile. Output is discarded; errors go to the temp file. The `if !` means "it failed".
if ! "$xcrun" notarytool history --keychain-profile "$profile" >/dev/null 2>"$check_error"; then
    # Does the error text say the profile does not exist? -E extended pattern, -i ignore case, -q no output.
    if /usr/bin/grep -Eiq 'no keychain (password )?item (was )?(found )?for profile' "$check_error"; then
        # Delete the temp file (-f: no error if gone; -- ends options).
        /bin/rm -f -- "$check_error"
        # Tell the person which profile is missing.
        print -r -- "Notarisation profile \"$profile\": profile not found."
        # Give the one-time command that stores the credentials. The person types their own password; this script never sees it.
        print -r -- "NOT NOTARISED: run once: xcrun notarytool store-credentials $profile --apple-id YOUR_APPLE_ID --team-id $team_id"
        # Reassurance that nothing secret is stored in the repository.
        print -r -- "(it prompts for the app-specific password; nothing is stored in this repository). Then build again."
        # Record the outcome so the build notes say NOT NOTARISED (rule A16.3).
        write_record "NOT NOTARISED (profile \"$profile\" not found)" "Store the profile once with: xcrun notarytool store-credentials $profile --apple-id YOUR_APPLE_ID --team-id $team_id"
        # Success status: the build goes on without notarisation, as the rule says (build anyway, mark it clearly).
        exit 0
    fi
    # A different failure: delete the temp file.
    /bin/rm -f -- "$check_error"
    # Explain on standard error (-u2 = file descriptor 2).
    print -u2 -r -- "Notarisation could not check profile \"$profile\": notarytool failed for a reason other than a missing profile (no network, an agreement to accept in your Apple developer account, or a password that was revoked)."
    # Say what to do next.
    print -u2 -r -- "The release build stops. Fix that, or run: xcrun notarytool history --keychain-profile $profile  to see Apple's own message, then build again."
    # Record that notarisation was not checked.
    write_record "NOT CHECKED (notarytool failed for profile \"$profile\")" "The release build stopped; notarytool failed for a reason other than a missing profile."
    # Failure status: a release build must not carry on when notarisation might have worked.
    exit 1
fi
# The profile exists: delete the temp file.
/bin/rm -f -- "$check_error"

# A temporary folder for the zip and the reply, with a unique name.
work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/MWBMPartners-Notary.XXXXXXXX")
# Delete that folder when the script exits for any reason (EXIT trap), so no zip is left behind.
trap '/bin/rm -rf -- "$work"' EXIT
# Path of the zip to upload.
submission_zip="$work/MeedyaMuxer-notarisation.zip"
# Make the zip. -c create, -k zip format, --keepParent keeps the .app folder itself inside the zip (notarytool needs that).
"$ditto" -c -k --keepParent "$bundle" "$submission_zip"

# Tell the person; Apple can take a while.
print -r -- "Submitting to Apple for notarisation (this can take several minutes)..."
# File that receives notarytool's JSON reply.
result="$work/submit.json"
# Upload and wait for Apple's answer. --wait keeps the command running until Apple has decided; --timeout 1800 gives up
# after 30 minutes; --output-format json makes the reply machine-readable. `|| true` stops the script (set -e) when
# notarytool fails, because the failure is handled below from the reply file.
"$xcrun" notarytool submit "$submission_zip" --keychain-profile "$profile" --wait --timeout 1800 \
    --output-format json > "$result" || true
# Pull the "id" field from the JSON reply (empty if the file cannot be read).
submission_id=$("$python" -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id",""))' "$result" 2>/dev/null || true)
# Pull the "status" field ("Accepted", "Invalid" ...).
outcome=$("$python" -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status",""))' "$result" 2>/dev/null || true)
# Show both; "unknown" if either is empty.
print -r -- "Submission ID: ${submission_id:-unknown}   Status: ${outcome:-unknown}"

# Anything but Accepted is a failure.
if [[ "$outcome" != Accepted ]]; then
    # Say so, then show Apple's reasons.
    print -u2 -r -- "Apple did not accept the app (status: ${outcome:-unknown}). Reasons from Apple's log:"
    # Reasons can only be fetched when there is an ID.
    if [[ -n "$submission_id" ]]; then
        # Fetch Apple's log and show its issues. The log is piped to a small Python program (see the quoted code below) that
        # prints one "- severity: message (path)" line per issue, or the summary when there are none, or the raw text if the reply is
        # not JSON. Output goes to standard error (>&2). `|| true` keeps a failure here from hiding the real status.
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
    # Record the refusal and the ID for the build notes.
    write_record "NOT NOTARISED (Apple status ${outcome:-unknown})" "Submission ID: ${submission_id:-unknown}"
    # Fail the release build.
    exit 1
fi

# Accepted. Attach the notarisation ticket to the app so it opens without contacting Apple (works offline).
"$xcrun" stapler staple "$bundle"
# Check that the ticket is attached and valid. With set -e a failure here stops the script.
"$xcrun" stapler validate "$bundle"
# Gatekeeper must now accept the app as notarised, without asking Apple.
# Ask Gatekeeper to assess the app as if it were being opened. --assess --type execute -vv gives the verdict and its
# source on stderr, so 2>&1 captures it; `|| true` keeps a rejection from stopping the script before it is judged below.
assessment=$("$spctl" --assess --type execute -vv "$bundle" 2>&1 || true)
# Show the verdict.
print -r -- "$assessment"
# Require both the word "accepted" and "source=Notarized Developer ID" (not just a locally signed app).
if [[ "$assessment" != *accepted* || "$assessment" != *"source=Notarized Developer ID"* ]]; then
    # Explain the failure.
    print -u2 -r -- "Gatekeeper did not report \"accepted source=Notarized Developer ID\" for the stapled app."
    # Record it, with the verdict on one line (${var//old/new} replaces each newline with " | ").
    write_record "NOT VERIFIED (stapled, but Gatekeeper did not accept it as notarised)" "Submission ID: $submission_id" "spctl: ${assessment//$'\n'/ | }"
    # Fail the release build.
    exit 1
fi
# The first line of the verdict that contains "source=" (zsh: (f) splits at newlines, [(r)pattern] picks the first match).
spctl_line=${${(f)assessment}[(r)*source=*]}
# Success record.
write_record "Accepted, stapled and checked by Gatekeeper" "Submission ID: $submission_id" "spctl: $spctl_line"
# Final message.
print -r -- "Notarised and stapled. Submission ID $submission_id."
