# D-470 · The DiscDB lookup is optional and sends only a fingerprint; an .odm.json file can be exported; MeedyaDB stores both fingerprints

**Date:** 2026-12-18
**Status:** in force

**Question:** How does MeedyaMuxer work with The DiscDB (thediscdb.com, a community website of DVD and Blu-ray information) and with MeedyaDB (the owner's own disc database)? (owner, 18 December 2026, in chat, answering four questions; research on [issue #619](https://github.com/MeedyaSuite/MeedyaMuxer/issues/619))
**Answer:** (1) The app may later offer an optional lookup in The DiscDB that is off by default and sends only a short fingerprint of the disc (plus the connection's address, which no web request can avoid), never file names, paths or user details. (2) The app is not to ask The DiscDB for a key to send data to it yet; submitting is reconsidered once disc listing exists. (3) MeedyaMuxer may offer to save an `.odm.json` file (The DiscDB's open, still-draft file format that describes a disc without personal details) for a disc, as an export the person keeps or shares themselves; nothing is sent. (4) MeedyaDB should store The DiscDB's fingerprint next to its own for each disc; this is to be filed as an issue for MeedyaDB. Anything sent anywhere shows its exact content first and never happens automatically.
**Rules out:** automatic or hidden submissions; computing the protected-disc identifier (AACS) used by some databases; contacting The DiscDB's maintainers in the owner's name without the owner doing it.
**Where:** nothing built yet; findings are in issue #619.
**Supersedes:** none.
