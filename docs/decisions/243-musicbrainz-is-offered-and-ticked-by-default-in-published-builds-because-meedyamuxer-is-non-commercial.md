# D-243 · MusicBrainz is offered, and ticked by default, in published builds because MeedyaMuxer is non-commercial

**Date:** 2026-12-07
**Status:** in force

**Question:** MusicBrainz makes its web service free for non-commercial use and asks commercial users to contact its owners (MetaBrainz). Is MeedyaMuxer non-commercial, and may the music lookup be on in published builds? (#391, plan question Q2)
**Answer:** the owner decided on 7 December 2026: MeedyaMuxer is non-commercial, so the music lookup ships ON in published builds. The app still shows the MusicBrainz credit, follows its limit of about one request a second, and sends the User-Agent of D-244. If the owner later registers MWBM Partners with MetaBrainz or MeedyaMuxer becomes commercial, this decision is to be revisited with a new decision that supersedes this one.
**Rules out:** hiding the music lookup in published builds; leaving MusicBrainz out of published builds; ignoring the rate limit or the credit.
**Where:** the MusicBrainz tick in the Catalogs settings (ticked by default, no key needed; D-217); the credit caption and links (D-212, D-195, D-227); `src/music_catalog.py`.
**Supersedes:** nothing.

**Issue:** [#391](https://github.com/MeedyaSuite/MacRemuxHelper/issues/391)
