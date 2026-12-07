# D-191 · Which source wins for each kind of fact; differing values are always shown with every source's value

**Date:** 2026-12-06
**Status:** in force

**Question:** when two tools state the same fact differently, which does the view show? (#349)
**Answer:** Each kind of fact has a stated order of preference (the table `PREFERENCE` in `src/properties_model.py`, with one plain sentence per rule). The preferred value is shown. When another source states a different value, the fact is marked and a popover lists every source's value, the rule and a note. Nothing any source states is dropped; a fact only one source gives is shown with that source named.
**Rules out:** silently choosing one value; hiding a disagreement; averaging or merging values.
**Where:** `src/properties_model.py` (`PREFERENCE`, `RULE_TEXT`, `merge_fact`); `DifferencePopover` in `src/PropertiesView.swift`; `tests/test_properties_model.py`.
**Supersedes:** none

**Issue:** [#349](https://github.com/MeedyaSuite/MacRemuxHelper/issues/349)
