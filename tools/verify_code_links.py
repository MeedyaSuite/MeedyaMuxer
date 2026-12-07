#!/usr/bin/env python3
# Re-checks every URL in docs/code-reference-links.md, the list of verified documentation links that the code-comment
# standard (B1) allows comments to cite. Run it by hand before a sweep or when a link is suspected dead; it needs network
# access and the curl program, and it changes no files. The links file records the date of the last full check.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Re-check every URL in docs/code-reference-links.md.

Usage: python3 tools/verify_code_links.py [path-to-markdown]
Exit 0 when every URL answers HTTP 200 (after up to 5 redirects); exit 1 and
print the failures otherwise. Uses curl, with a short polite delay between
requests. Only lines of the form "- <URL> - description" are checked.
"""
# re finds the link lines in the Markdown file (https://docs.python.org/3/library/re.html).
import re
# subprocess runs curl, one process per URL (https://docs.python.org/3/library/subprocess.html).
import subprocess
# sys gives access to the command line and sets the exit status.
import sys
# time.sleep spaces the requests out so no web site is hammered (https://docs.python.org/3/library/time.html).
import time
# Path locates the links file relative to this script (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path

# The links file used when no path is given on the command line: docs/code-reference-links.md at the repository root
# (this script lives in tools/, so go up two levels from the resolved file path).
DEFAULT = Path(__file__).resolve().parent.parent / "docs" / "code-reference-links.md"
# A link line is '- <URL> - description'; group 1 captures the URL between the angle brackets (no spaces, http or https).
# Anchoring at ^ means links mentioned in prose or headings are not checked.
LINE = re.compile(r"^- <(https?://[^>\s]+)>")


# Asks one web site for one URL and returns the final HTTP status code as text ('200' when fine, '000' when curl itself failed).
# Input: a URL. Side effect: runs curl as a child process. Never raises for a dead link; the caller compares the code.
def check(url):
    # Command: -sIL = -s silent, -I send a HEAD request (headers only), -L follow redirects; --max-redirs 5 caps the chain,
    # -m 20 gives up after 20 seconds, -A sets a browser-like user agent (some sites refuse curl's default),
    # -o /dev/null discards the body, -w prints only the final status code.
    cmd = ["curl", "-sIL", "--max-redirs", "5", "-m", "20", "-A",
           "Mozilla/5.0 (link-check)", "-o", "/dev/null", "-w", "%{http_code}", url]
    # Run curl and keep its printed status code; capture_output keeps it off the screen, text=True gives a str.
    code = subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
    # Status codes that usually mean "this server does not accept HEAD" (405, 501), blocks it (403) or curl failed (000).
    if code in ("405", "403", "000", "501"):  # some servers refuse HEAD; retry with GET
        # Replace the combined option "-sIL" with "-sL" (dropping -I) so the same command now makes an ordinary GET request.
        cmd[1] = "-sL"
        # Ask again and take the new status code.
        code = subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
    # The status code as text, for example '200'.
    return code


# Entry point. Input: optional first argument, a Markdown file path. Reads that file, checks each link, prints one FAIL
# line per bad link and a summary. Returns 0 when every link answered 200, otherwise 1.
def main():
    # Use the path given on the command line, or the default links file.
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    # URLs collected from the file, in file order.
    urls = []
    # Go through the file one line at a time.
    for line in path.read_text(encoding="utf-8").splitlines():
        # match() tests the start of the line only.
        m = LINE.match(line)
        # A match means this is a link line.
        if m:
            # Keep just the URL (group 1).
            urls.append(m.group(1))
    # (url, code) pairs for every link that did not answer 200.
    failures = []
    # Check each link in turn (one at a time, on purpose).
    for url in urls:
        # Ask the server for this URL.
        code = check(url)
        # Anything other than 200 after redirects counts as a failure.
        if code != "200":
            # Remember it for the summary count.
            failures.append((url, code))
            # Show it straight away so a long run gives early news.
            print("FAIL", code, url)
        # Pause 0.3 seconds between requests to stay polite to the sites.
        time.sleep(0.3)
    # Summary line, always printed.
    print(f"{len(urls)} links checked, {len(failures)} failed")
    # Exit status for the shell: 1 when any link failed.
    return 1 if failures else 0


# Run main() only when started as a script; sys.exit hands its result to the shell as the exit status.
if __name__ == "__main__":
    sys.exit(main())
