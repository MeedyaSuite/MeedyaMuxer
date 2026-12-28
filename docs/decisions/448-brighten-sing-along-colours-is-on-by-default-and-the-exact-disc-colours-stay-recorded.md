# D-448 · "Brighten sing-along colours" is on by default; the exact disc colours stay recorded

**Date:** 2026-12-16
**Status:** in force

**Question:** The sing-along text track made from an animated PGS track (D-445) has a setting "Brighten sing-along colours", because the disc's own colours are dim and the three states (not yet sung, being sung, sung) are hard to tell apart over bright video. Should that setting be on or off by default? (owner, 16 December 2026, in chat: "great idea for 'Brighten sing-along colours'. But can we have that setting enabled being the default?")
**Answer:** On by default. Brightening keeps each colour's hue and keeps the three states clearly different from each other. The exact original disc colours are always recorded in the track's data file and review file, and the original bitmap (`.sup`) copy is kept, so a user can turn the setting off and get the exact disc colours.
**Rules out:** shipping the setting off by default; brightening in a way that makes two of the three states look the same; throwing away the exact original colours.
**Where:** branch `b90-sing` (built by a Sonnet builder; not in build 89); issue #598.
**Supersedes:** none.
**Refines:** [D-445](445-the-sing-along-text-track-made-from-an-animated-pgs-track-keeps-the-original-colours-and-every-colour-swap.md): the colours written into the subtitle are brightened by default, while the exact original colours stay recorded.
