#!/usr/bin/env python3
"""Re-check every URL in docs/code-reference-links.md.

Usage: python3 tools/verify_code_links.py [path-to-markdown]
Exit 0 when every URL answers HTTP 200 (after up to 5 redirects); exit 1 and
print the failures otherwise. Uses curl, with a short polite delay between
requests. Only lines of the form "- <URL> - description" are checked.
"""
import re
import subprocess
import sys
import time
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent.parent / "docs" / "code-reference-links.md"
LINE = re.compile(r"^- <(https?://[^>\s]+)>")


def check(url):
    cmd = ["curl", "-sIL", "--max-redirs", "5", "-m", "20", "-A",
           "Mozilla/5.0 (link-check)", "-o", "/dev/null", "-w", "%{http_code}", url]
    code = subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
    if code in ("405", "403", "000", "501"):  # some servers refuse HEAD; retry with GET
        cmd[1] = "-sL"
        code = subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
    return code


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    urls = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = LINE.match(line)
        if m:
            urls.append(m.group(1))
    failures = []
    for url in urls:
        code = check(url)
        if code != "200":
            failures.append((url, code))
            print("FAIL", code, url)
        time.sleep(0.3)
    print(f"{len(urls)} links checked, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
