# D-476 · A disc image with no protection marks is read, and the guide says the person must have the right to use it

**Date:** 2026-12-20
**Status:** in force

**Question:** A disc image (ISO) whose copy protection was removed by some other tool looks exactly like a disc that never had protection; MeedyaMuxer can only refuse images that still show protection marks. What should it do with an image that has no protection marks? (owner, 20 December 2026, question card; [issue #635](https://github.com/MeedyaSuite/MeedyaMuxer/issues/635))
**Answer:** It reads the image like any unprotected disc. The guide says plainly that the person must have the right to use the disc or image. Images that still carry protection marks (AACS or BD+ files, set copy-permission bits, DVD scrambling bits) are refused as [D-469](469-optical-discs-are-read-only-when-unprotected-and-the-app-never-removes-copy-protection-audio-cd-ripping-and-sacd-images-are-out.md) says.
**Rules out:** refusing images because their name or fingerprint matches a known commercial release (that would need an online lookup, which [D-470](470-the-discdb-lookup-is-optional-and-sends-only-a-fingerprint-an-odm-file-can-be-exported-and-meedyadb-stores-both-fingerprints.md) keeps optional and off, and would refuse legitimate copies); asking the person to prove where an image came from; any decryption or protection removal. Nothing in [D-469](469-optical-discs-are-read-only-when-unprotected-and-the-app-never-removes-copy-protection-audio-cd-ripping-and-sacd-images-are-out.md) is narrowed.
**Where:** nothing built yet; [the plan](../plans/disc-angles-and-seamless-branching.md) (protection checks, stage 2 and 3; guide text, stage 6); [issue #635](https://github.com/MeedyaSuite/MeedyaMuxer/issues/635).
**Supersedes:** none.
**Related:** [D-469](469-optical-discs-are-read-only-when-unprotected-and-the-app-never-removes-copy-protection-audio-cd-ripping-and-sacd-images-are-out.md) and [D-470](470-the-discdb-lookup-is-optional-and-sends-only-a-fingerprint-an-odm-file-can-be-exported-and-meedyadb-stores-both-fingerprints.md).
