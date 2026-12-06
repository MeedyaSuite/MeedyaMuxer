# D-147 · Leftover working folders are found and offered, and only folders that hold only copies are cleared by themselves

**Date:** 2026-12-06
**Status:** in force

**Question:** a job ended without a chance to clean up (a crash, a force quit, a power cut) leaves its hidden working folder beside the destination, perhaps very large. What does the app do about it, and does quitting during a job stop and clean up as Stop does? (#315)
**Answer:** the owner, 4 December 2026: include it. Every working folder the app makes comes from one list (`job_control.KINDS`) and carries a marker saying that the app made it, for which kind of job, by which process, and what it holds (only copies, a finished checked file not yet saved, or the only good copy while an original is being replaced); the running worker also holds a lock on it. A folder is in use if its lock is held or the process that made it is still the same running process; age alone is never enough. When the app starts (folders recorded as in progress) and when a job targets a folder, the worker looks: a marked folder that is not in use and holds only copies is removed and said so in the Run Log; any other is offered, with name, size, date and kind of job, and moved to the Trash only if the person chooses (Keep is the default). A folder without a marker (an earlier version) is offered once it is a day old and never removed by itself. Links are never followed, and only folders with the app's own names and its own marker are looked at. Publishing and replacing an original mark the folder before they begin, so a kill at that moment keeps it (the rule of R9). Quitting while a remux or join runs asks "Stop and Quit", which stops it as Stop does and quits when it has ended; a logout is answered the same way. The metadata save is now stoppable and cleans up on a termination signal too. Applied from D-086 and the existing rule that nothing that may hold the only good copy is deleted without agreement.
**Rules out:** removing a folder a running job holds; removing by age alone; removing anything that may hold the only good copy, or whose contents are not known, without the person's choice; following a link or looking in a folder without the app's own name and marker; permanent deletion of anything offered to the person (it goes to the Trash); a new kind of working folder that is not on the list; tests that use the real Trash.
**Where:** `src/job_control.py` (`KINDS`, `staging`, `precious`, `in_use`), `src/leftovers.py`, `src/remux_helper.py`, `src/library_metadata.py`, `src/flac_removal.py`, `src/MacRemuxHelperApp.swift` (offer, Stop and Quit); `tests/test_leftovers.py`.
**Supersedes:** nothing.

**Issue:** [#315](https://github.com/MeedyaSuite/MacRemuxHelper/issues/315)

**Superseded in part by:** D-153
