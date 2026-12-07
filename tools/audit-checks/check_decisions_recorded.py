#!/usr/bin/env python3
# Audit check: confirms the decision register in docs/decisions/ is well formed, indexed and never rewritten; run by hand or CI,
# exit 0 when sound, 1 with FAIL lines otherwise (see the long description below for the eight checks).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""
The decision register is kept, and rows are superseded rather than edited.

Path: tools/audit-checks/check_decisions_recorded.py

WHY THIS EXISTS
---------------
The owner, 4 November 2026: *"we need to be firm about recording decisions and
checking those records on this device"*. Said after noticing that the same
question had been put to them more than once.

It had been. Whether to require tests before a change reaches the `alpha`
branch was asked **three times** on 3-4 November and answered three different
ways. The second ask was defensible — a measured fact had unseated the first
answer — and the third was the owner's own prompt. But three answers now exist
for one question, and the owner's words for the cost are the reason this check
is here: it *"delays development and release readiness but also risks
convoluted/fragmented code"*.

**The structural cause was that decisions were recorded in four places and
none of them was complete**: `.claude/CLAUDE.md`, several memory files,
`.claude/HANDOFF.md`, and issue comments. Scattered records read as no record,
because there is nothing to search. `docs/decisions/` is the one register,
and this check is what stops it quietly falling out of use.

WHAT IT CHECKS
--------------
  1. `docs/decisions/` exists and holds one file per decision.
  2. **Every row is well formed** — a `D-NNN` number, a date, and the four
     labelled parts a row has to carry. A row missing its answer is a row
     nobody can follow.
  3. **Numbers are unique and never reused.** Reusing one is how a supersession
     silently overwrites what it was meant to preserve.
  4. **Every `supersedes` and `superseded by` names a row that exists.** A
     dangling reference is the shape #678 is about: a pointer that has stopped
     pointing anywhere.
  5. **A row the register says is superseded must say so**, and the row that
     supersedes it must name it back. One-way links are how two live answers
     end up on record for one question.
  6. **The count only grows.** The register is append-only, so the number of
     decision files must be at least MINIMUM_ROWS — which is raised by hand
     when records are added. Deleting an earlier record fails here, even when
     a later number is still present.
  7. **The index and the folder agree.** A decision file with no row in
     `docs/decisions/README.md`, or a row naming a file that is not there, both
     fail. An index that has quietly stopped listing everything is the same
     fault as no index.
  8. **The instruction files point rather than restate.** A dated "the owner
     decided X" line in `.claude/CLAUDE.md` or `.OpenAI/CONTEXT.md` must carry a
     `D-NNN` number within a few lines, so a reader can reach the record. This
     is the drift check the owner asked for: those files are where the
     duplication grew, and a decision restated in full in two places is how two
     versions of it come to exist.

WHAT THIS CANNOT DO, said plainly because an overstated guarantee is worse than
none
---------------------------------------------------------------------------
  * **It cannot tell whether a decision was actually SEARCHED FOR before a
    question was asked.** Nothing can. That is a rule, kept by the person doing
    the work, and this check only makes the register trustworthy enough to be
    worth searching.
  * **It cannot tell whether a row is TRUE**, or whether what it says was
    implemented. "Where" is prose.
  * **It does not find a decision that was never written down.** A question
    answered and then forgotten leaves no trace for it to catch. The only
    defence is the habit.
  * It does not compare the register with the owner's actual words. A row that
    misstates an answer passes.

Package: WebMS-Intra / audit checks
Author: Claude Opus 5 (for MWBM Partners Ltd, t/a MWservices)
Copyright: All Rights Reserved -- MWBM Partners Ltd
Version: 1.0.0
"""

# Lets the type hints below (dict[str, ...], list[str]) work on Python 3.9, where they are not otherwise valid at run time.
from __future__ import annotations

# os.path builds paths that work on any platform; os.listdir lists the decision files.
import os
# Regular expressions parse the decision rows and find supersession links (https://docs.python.org/3/library/re.html).
import re
# sys.exit passes the check's result to the shell as the process exit code.
import sys

# The decision folder, relative to the repository root. One file per decision lives here (the register itself).
DECISIONS = os.path.join("docs", "decisions")
# The index file that must list every decision file.
INDEX = os.path.join(DECISIONS, "README.md")

# Files in the folder that are not decisions.
# A set, so membership tests are fast and the intent (a fixed list of names) is clear.
NOT_A_DECISION = {"README.md"}

# Where a decision must NOT be restated in full. These files explain the RULES;
# the decision itself lives once, in docs/decisions/. A dated "the owner
# decided X" line here must carry a decision number, so the reader can get to
# the record (the owner, 4 November 2026).
# Tuple of the instruction files checked by the drift test (check 8 in the header); paths built with os.path.join.
POINTER_FILES = (
    os.path.join(".claude", "CLAUDE.md"),
    os.path.join(".OpenAI", "CONTEXT.md"),
)

# A dated claim that the owner decided something.
# Matches phrases like "the owner, 4 November 2026" or "owner's decision of 4 November 2026"; group 1 is the date.
# re.I makes it case-insensitive. The literal pieces are split over lines only for readability.
OWNER_CLAIM = re.compile(
    r"(?:the owner,?|owner'?s? (?:decision|choice) of)\s+"
    r"(\d{1,2} [A-Z][a-z]+ 2026)", re.I
)
# A decision number anywhere near it.
# Matches a decision number such as D-157; \b stops it matching inside a longer word.
NUMBER_NEARBY = re.compile(r"\bD-\d{3}\b")

# Raised BY HAND when rows are added. The register is append-only, so this can
# only ever go up — it is what makes a rewrite that drops history fail.
# The floor for the number of decision files (check 6 in the header); raise it by hand whenever decisions are added.
MINIMUM_ROWS = 157

# `## D-014 · 2026-10-30 · One job per document`
# NOTE: ROW (a "## D-NNN · date · title" heading, the shape of a row in a single register file) is not used anywhere in this
# file; decision files are read through the first-line pattern in main() instead. The header text also still names
# .claude/DECISIONS.md, while the code reads docs/decisions/ only. (Second pass C corrected that header text to name
# docs/decisions/; this NOTE keeps the record that ROW is unused.)
ROW = re.compile(r"^##\s+(D-(\d{3}))\s+·\s+(\d{4}-\d{2}-\d{2})\s+·\s+(.+?)\s*$")

# The parts every row carries.
# Tuple of the labels every decision file must contain, matched as plain text.
REQUIRED = ("**Question:**", "**Answer:**")
# One of these must be present: a row either rules something out, or is
# superseded (in which case what it ruled out no longer matters).
# Tuple: a file needs at least one of these. The second ends before the closing text so "Superseded by" and "Superseded in part" both match.
EITHER = ("**Rules out:**", "**Superseded")   # matched case-insensitively below

# Both directions, and CASE-INSENSITIVELY. The first version matched
# "SUPERSEDED BY" in capitals only, so a row written "Superseded in part by:"
# read as having no back-link and the check cried wolf on its own register —
# caught on the first run, which is the right time.
# Matches "**Supersedes:** D-012" (or "in part"); group 1 is the rest of the line, which names the decision numbers.
# \*\* matches the literal Markdown bold marks; (?: ... )? is a non-capturing optional group.
SUPERSEDES = re.compile(r"\*\*Supersedes(?: in part)?:\*\*\s*(.+)", re.I)
# Matches "**Superseded by:** D-020" in the forms the files use; group 1 is the number (letters, digits and hyphens).
SUPERSEDED_BY = re.compile(r"\*\*Superseded(?: in part)? by:?\*?\*?\s*([A-Z0-9-]+)", re.I)


# Finds the repository root so the check works from any current directory.
def repo_root() -> str:
    """The repository root, from this file's own position."""
    # The folder holding this script (tools/audit-checks); abspath makes it independent of how the script was started.
    here = os.path.dirname(os.path.abspath(__file__))
    # Two levels up from tools/audit-checks is the repository root.
    return os.path.dirname(os.path.dirname(here))


# Runs every check and returns the exit code: 0 when the register is sound, 1 when any problem was found.
# Reads docs/decisions/*.md, docs/decisions/README.md and the instruction files; prints a report; writes nothing.
def main() -> int:
    # Absolute path of the repository.
    root = repo_root()
    # The decision folder on disk.
    folder = os.path.join(root, DECISIONS)
    # The index file on disk.
    index_path = os.path.join(root, INDEX)

    # Check 1: the folder must exist. `is False` is used throughout this file instead of `not`, as the repository's check style.
    if os.path.isdir(folder) is False:
        # Report that the register folder is missing, and why it matters.
        print(
            f"FAIL: {DECISIONS} is not there. It is the one register of decisions the "
            f"owner has made, and the rule in ~/.claude/CLAUDE.md says it is searched "
            f"before any question is put to them. It lives outside any one assistant's "
            f"folder on purpose, so every tool reads the same record."
        )
        # Exit code 1 means the check failed.
        return 1
    # Check 7 needs the index, so its absence is a failure on its own.
    if os.path.isfile(index_path) is False:
        # Report the missing index.
        print(f"FAIL: {INDEX} is not there, so nothing lists the decisions.")
        # Fail: nothing lists the decisions.
        return 1

    # Every decision file name, in order. A generator expression filters to Markdown files that are not the index.
    names = sorted(
        name for name in os.listdir(folder)
        if name.endswith(".md") and name not in NOT_A_DECISION
    )
    # An empty folder means the register is missing its content.
    if len(names) == 0:
        # Report that the folder has no decision files.
        print(f"FAIL: {DECISIONS} holds no decision files.")
        # Fail.
        return 1

    # D-number -> {file, body, title} for every well-formed decision file.
    rows: dict[str, dict[str, object]] = {}
    # Every failure message found; printed at the end, and any entry makes the exit code 1.
    problems: list[str] = []

    # First pass: read each file, check its first line and file name, and collect it into `rows`.
    for name in names:
        # The with-statement closes the file even on error; UTF-8 because the files contain characters such as the middle dot.
        with open(os.path.join(folder, name), "r", encoding="utf-8") as handle:
            # The whole file as text.
            body = handle.read()
        # The first line must look like "# D-123 · A title"; group 1 is the number, group 2 its digits, group 3 the title.
        match = re.match(r"^#\s+(D-(\d{3}))\s+·\s+(.+?)\s*$", body.split("\n")[0])
        # A first line in the wrong shape cannot be cited by number.
        if match is None:
            # Report the file whose first line has the wrong shape.
            problems.append(
                f"{name}: its first line is not `# D-NNN · a title`, so nothing can "
                f"cite it by number."
            )
            # Skip the rest of the checks for this file.
            continue
        # For example "D-123".
        number = match.group(1)
        # The file name must begin with the same three digits and a hyphen, so the folder sorts in decision order.
        if re.match(r"^" + match.group(2) + r"-", name) is None:
            # Report the file name that does not start with its number.
            problems.append(
                f"{name}: the file name does not start with its own number "
                f"({match.group(2)}), so the folder cannot be read in order."
            )
        # Check 3: a number seen already means two files claim it.
        if number in rows:
            # Report the reused number.
            problems.append(
                f"{number} appears twice ({name} and {rows[number]['file']}). A number "
                f"must never be reused: reusing one is how a supersession silently "
                f"overwrites the row it was meant to preserve."
            )
            # Keep the first one and move on, so later checks do not use a duplicate.
            continue
        # Record this decision for the checks below.
        rows[number] = {"file": name, "body": body, "title": match.group(3)}

    # Second pass: per-decision checks (2, 4 and 5 in the header), in number order.
    for number in sorted(rows):
        # str() is only to satisfy the dict's loose value type.
        body = str(rows[number]["body"])
        # The file name, used in messages.
        name = rows[number]["file"]
        # Check 2: each required label must appear.
        for part in REQUIRED:
            # Plain substring test.
            if part not in body:
                # Report the missing label.
                problems.append(f"{number} ({name}) has no {part} — a record nobody can follow.")
        # Case-insensitive test that the file either rules something out or is superseded.
        if any(part.lower() in body.lower() for part in EITHER) is False:
            # Report a file that neither rules anything out nor is superseded.
            problems.append(
                f"{number} ({name}) says neither what it rules out nor that it has been "
                f"superseded. One or the other is what makes a record usable."
            )
        # Every decision must carry its date.
        if "**Date:**" not in body:
            # Report the missing date.
            problems.append(f"{number} ({name}) has no date.")

        # Check 4 and 5, forward direction: for each "Supersedes" line, look at the numbers it names.
        for cited in SUPERSEDES.findall(body):
            # Every decision number named on that line.
            for other in re.findall(r"D-\d{3}", cited):
                # Check 4: the named decision must exist.
                if other not in rows:
                    # Report a supersession that points at nothing.
                    problems.append(f"{number} says it supersedes {other}, which is not a decision here.")
                # Check 5: the named decision must say it has been superseded (a two-way link).
                elif "superseded" not in str(rows[other]["body"]).lower():
                    # Report a one-way supersession.
                    problems.append(
                        f"{number} supersedes {other}, but {other} does not say so. A one-way "
                        f"link is how two live answers end up on record for one question."
                    )
        # Check 4 and 5, backward direction: for each "Superseded by" line, the other decision must exist and name this one.
        for other in SUPERSEDED_BY.findall(body):
            # The superseding decision must exist.
            if other not in rows:
                # Report a superseded-by pointer to a missing decision.
                problems.append(f"{number} says it is superseded by {other}, which is not a decision here.")
            # And it must mention this number back.
            elif number not in str(rows[other]["body"]):
                # Report that the superseding decision does not name this one back.
                problems.append(f"{number} says {other} supersedes it, but {other} does not name it back.")

    # The index must list every file, and name no file that is not there.
    # Check 7: read the index.
    with open(index_path, "r", encoding="utf-8") as handle:
        # The whole index as text.
        index_text = handle.read()
    # Every decision file must be mentioned in the index.
    for number in sorted(rows):
        # A plain substring test is enough: the index lists each D-number.
        if number not in index_text:
            # Report a decision missing from the index.
            problems.append(
                f"{number} is not listed in {INDEX}. An index that has quietly stopped "
                f"listing everything is the same fault as no index."
            )
    # Every Markdown link in the index of the form ](123-some-name.md) must point at a file that exists.
    for cited in re.findall(r"\]\((\d{3}-[a-z0-9-]+\.md)\)", index_text):
        # A link to a missing file.
        if cited not in names:
            # Report a link to a file that is not there.
            problems.append(f"{INDEX} links to {cited}, which is not in the folder.")

    # The highest decision number, for the report line (default 0 when there are no rows).
    highest = max((int(number.split("-")[1]) for number in rows), default=0)
    # Check 6: the count may only grow.
    if len(rows) < MINIMUM_ROWS:
        # Report that the register has shrunk.
        problems.append(
            f"{len(rows)} decision(s) found, below MINIMUM_ROWS "
            f"({MINIMUM_ROWS}). The register is APPEND-ONLY, so this can only mean "
            f"history has been dropped. If decisions were genuinely added, raise "
            f"MINIMUM_ROWS in {os.path.basename(__file__)} in the same change."
        )

    # The drift check: the instruction files POINT, they do not restate.
    # Check 8: counts dated owner claims in the instruction files that have no D-number nearby.
    drift = 0
    # Look at each instruction file.
    for relative in POINTER_FILES:
        # Full path.
        path = os.path.join(root, relative)
        # A project may not have one of these files; that is fine.
        if os.path.isfile(path) is False:
            # Next file.
            continue
        # Read the file.
        with open(path, "r", encoding="utf-8") as handle:
            # Split into lines so a window around a claim can be examined.
            lines = handle.read().split("\n")
        # enumerate gives each line with its zero-based position.
        for index_no, line in enumerate(lines):
            # Only lines that claim an owner decision on a date matter.
            if OWNER_CLAIM.search(line) is None:
                # Skip other lines.
                continue
            # The two lines before and after, joined; max(0, ...) stops the slice starting before the first line.
            window = "\n".join(lines[max(0, index_no - 2):index_no + 3])
            # A decision number in that window means the claim points to its record.
            if NUMBER_NEARBY.search(window) is None:
                # Count it for the report.
                drift += 1
                # Report the instruction-file line that has no decision number near it.
                problems.append(
                    f"{relative} line {index_no + 1} states a dated decision by the owner "
                    f"with no D-NNN number within two lines, so a reader cannot reach the "
                    f"record: {line.strip()[:90]}"
                )

    # The summary line, always printed, so a passing run still shows the size of the register.
    print(
        f"Decision register: {len(rows)} decision(s) in {DECISIONS}, highest "
        f"D-{highest:03d}, minimum {MINIMUM_ROWS}; {drift} un-pointed claim(s) in the "
        f"instruction files"
    )

    # Report every problem together rather than stopping at the first.
    if len(problems) > 0:
        # Blank line before the list.
        print("")
        # One FAIL line per problem.
        for problem in problems:
            # Prefix so the lines are easy to find in CI output.
            print(f"FAIL: {problem}")
        # Blank line after the list.
        print("")
        # Closing explanation of why the register must be trustworthy.
        print(
            f"{len(problems)} problem(s). The register is only worth searching if it can "
            f"be trusted, and it is searched before every question put to the owner."
        )
        # Fail.
        return 1

    # All checks passed.
    print("OK: every decision is well formed, indexed, and pointed to rather than restated.")
    # A reminder of what this check cannot prove, so a pass is not over-trusted.
    print(
        "   This CANNOT tell whether the register was searched before a question was "
        "asked, nor whether a decision is true. Those are habits, not checks."
    )
    # Success.
    return 0


# Run main only when the file is executed directly, not when imported.
if __name__ == "__main__":
    # Pass main's return value to the shell as the exit code.
    sys.exit(main())
