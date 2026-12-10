# D-304 · Season 0 (specials) is also searched for an episode and offered as a possible match, never a sure one

**Date:** 2026-12-10
**Status:** in force

**Question:** A file numbered season 1, episode 0 (a pilot) is listed by TheTVDB as season 0, episode 0, so the automatic search found nothing. The owner answered: "we should also allow for season-0 matching as well. Season 0 is often used for Specials".
**Answer:** When TheTVDB or TMDB has no episode with the file's season and number, the same episode number in season 0 is looked up as well. A season 0 result with the same number and a matching show name is ranked POSSIBLE under D-214, never SURE, so the person chooses it. A file that is itself season 0 is unchanged. Episode 0 is also accepted by the Video Station sidecar and the Plex hint. This applies D-214 and supersedes none.
**Rules out:** treating a season 0 match as sure and applying it without the person choosing; searching season 0 when the numbered season already has the episode; changing the file's own season and episode numbers (only the catalog's title, plot, date and ids are applied).
**Where:** `src/catalog_lookup.py` (`rank_candidates`), `src/remux_helper.py` (`episode_providers`: `tvdb_find`, `tmdb_find`), `docs/USER_GUIDE.md`; `tests/test_b81_season_zero.py`.
**Supersedes:** none.

**Issue:** [#491](https://github.com/MeedyaSuite/MeedyaMuxer/issues/491)
