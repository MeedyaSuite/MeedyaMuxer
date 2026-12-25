// Fixed cases for the join review window's state (src/apple/JoinReview.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/JoinReview.swift, LossNotice.swift, JoinAudioChoice.swift and JoinSoundDrift.swift by tests/test_join_review.py.
// Prints FAILED lines, then DONE.
import Foundation

@main
struct JoinReviewCheck_ {
    /// A loss of one clip.
    static func loss(_ id: String, file: String = "a.mkv", kind: String = "other") -> LossItem {
        var made = LossItem(itemID: id, kind: kind); made.file = file; return made
    }
    /// A question with the given answers; the worker recommends `recommended`.
    static func question(_ id: String, _ options: [ReviewOption], recommended: Int? = 0) -> ReviewQuestion {
        ReviewQuestion(id: id, prompt: id, options: options, recommended: recommended, preselected: recommended ?? 0)
    }
    /// A drift the worker offers.
    static func drift(_ id: String, _ ms: Int = 27) -> JoinSoundDrift.Item { JoinSoundDrift.Item(id: id, text: "The sound of clip 2 may be up to \(ms) ms early", ms: ms) }

    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check.
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        // Nothing to ask: no sections, no window, Join is on.
        var empty = JoinReviewState(first: JoinReviewCheck())
        check(empty.sections.isEmpty && !empty.isNeeded && empty.joinEnabled && empty.requiredTicks.isEmpty, "an empty check needs no window")
        check(!empty.returnApproves, "Return approves nothing when there is no question")
        check(empty.approval?.losses.isEmpty == true && empty.approval?.drift.isEmpty == true, "an empty approval")

        // Each section alone.
        var pairing = JoinReviewCheck(); pairing.pairing = [question("pair", [ReviewOption(label: "Match by language"), ReviewOption(label: "Match by order")])]
        var state = JoinReviewState(first: pairing)
        check(state.sections == [.pairing] && state.joinEnabled && state.requiredTicks.isEmpty, "pairing alone, no tick")
        check(state.selected("pair") == 0, "the recommended answer is chosen")
        check(state.returnApproves, "Return approves when every answer is the recommended one and no tick is needed")
        check(state.answer("pair", option: 1) == 2 && state.isChecking && !state.joinEnabled && state.joinBlocker == "Checking the clips…", "an answer asks for a check and Join waits")
        check(!state.returnApproves, "Return approves nothing while checking")
        check(state.receive(pairing, sequence: 2) && !state.isChecking && state.selected("pair") == 1, "the result is taken and the chosen answer stays")
        check(!state.returnApproves, "Return does not approve a non-recommended answer")

        var speakers = JoinReviewCheck(); speakers.speakers = [question("spk", [ReviewOption(label: "Keep 5.1"), ReviewOption(label: "Down to stereo")], recommended: 1)]
        state = JoinReviewState(first: speakers)
        check(state.sections == [.speakers] && state.selected("spk") == 1 && state.returnApproves, "speakers alone, recommended chosen")

        var sound = JoinReviewCheck(); sound.sound = [question("snd1", [ReviewOption(label: "Dolby Digital"), ReviewOption(label: "FLAC")]),
                                                      question("snd2", [ReviewOption(label: "DTS"), ReviewOption(label: "PCM")])]
        state = JoinReviewState(first: sound)
        check(state.sections == [.sound] && state.questions(in: .sound).count == 2 && state.questions(in: .pairing).isEmpty, "sound alone, two menus")
        check(state.returnApproves, "both menus recommended")
        _ = state.answer("snd2", option: 1)
        check(!state.returnApproves, "one menu changed")
        check(state.answer("snd2", option: 1) == nil && state.answer("nope", option: 0) == nil && state.answer("snd1", option: 9) == nil, "no request for a no-change, an unknown question or a position that is not there")
        // Recommended missing: Return never approves.
        var noRecommendation = JoinReviewCheck(); noRecommendation.sound = [question("snd", [ReviewOption(label: "a")], recommended: nil)]
        check(!JoinReviewState(first: noRecommendation).returnApproves, "no recommendation, no Return")

        // Lost details alone: shown when the join itself loses something; a tick is needed; Join stays off until ticked.
        var lost = JoinReviewCheck(); lost.allLosses = [loss("chapters")]
        state = JoinReviewState(first: lost)
        check(state.sections == [.lostDetails] && state.requiredTicks == [.lostDetails], "lost details alone")
        check(!state.joinEnabled && state.joinBlocker == "Tick the box to agree before joining.", "Join is off until the tick")
        check(state.approval == nil, "no approval until Join is on")
        check(!state.returnApproves, "Return needs no tick to be missing")
        state.setTick(.lostDetails, on: true)
        check(state.joinEnabled && state.approval?.losses.map(\.itemID) == ["chapters"], "ticked: Join is on and the approval holds exactly the shown ids")
        check(!state.returnApproves, "Return never approves when a tick was needed")
        state.setTick(.drift, on: true)
        check(!state.ticks.contains(.drift), "a tick that is not required cannot be switched on")

        // A loss that may never be agreed: Join off, no tick offered, the sentence says why.
        var never = JoinReviewCheck(); never.allLosses = [loss("video-units", kind: "video-units")]
        state = JoinReviewState(first: never)
        check(state.sections == [.lostDetails] && state.requiredTicks.isEmpty && !state.neverAgreeable.isEmpty, "never-agreeable loss: no tick")
        check(!state.joinEnabled && state.joinBlocker == LossNotice.notAgreeable, "Join stays off for ever")
        var unapprovable = loss("x"); unapprovable.approvable = false
        var never2 = JoinReviewCheck(); never2.allLosses = [loss("a"), unapprovable]
        check(!JoinReviewState(first: never2).joinEnabled, "an item the worker will not accept stays unagreeable")

        // Drift: ask needs a tick and offers Use MKV; keep only warns.
        var driftAsk = JoinReviewCheck(); driftAsk.drift = [drift("d1")]; driftAsk.canUseMKV = true
        state = JoinReviewState(first: driftAsk)
        check(state.sections == [.drift] && state.requiredTicks == [.drift] && state.driftOffersUseMKV && !state.joinEnabled, "drift alone (ask)")
        state.setTick(.drift, on: true)
        check(state.joinEnabled && state.approval?.drift.map(\.id) == ["d1"], "drift ticked")
        var driftKeep = driftAsk; driftKeep.driftMode = "keep"
        state = JoinReviewState(first: driftKeep)
        check(state.sections == [.drift] && state.requiredTicks.isEmpty && state.joinEnabled && state.driftWarnings.count == 1, "drift alone (keep) warns without a tick")
        check(!state.returnApproves, "Return needs a question to approve")
        var driftMKV = driftAsk; driftMKV.canUseMKV = false
        check(!JoinReviewState(first: driftMKV).driftOffersUseMKV, "no Use MKV when the output is already MKV")

        // Keyframe starts need a tick.
        var starts = JoinReviewCheck(); starts.keyframeStarts = ["Clip 2 starts 1.4 s earlier"]
        state = JoinReviewState(first: starts)
        check(state.sections == [.starts] && state.requiredTicks == [.starts] && !state.joinEnabled, "starts alone")
        state.setTick(.starts, on: true)
        check(state.joinEnabled, "starts ticked")

        // A refusal turns Join off and says why.
        var refused = JoinReviewCheck(); refused.refusal = "Clip 2 cannot be read."
        state = JoinReviewState(first: refused)
        check(!state.joinEnabled && state.joinBlocker == "Clip 2 cannot be read." && state.approval == nil, "a refusal blocks Join")

        // Everything together, in order.
        var all = JoinReviewCheck()
        all.pairing = [question("pair", [ReviewOption(label: "a"), ReviewOption(label: "b")])]
        all.speakers = [question("spk", [ReviewOption(label: "a"), ReviewOption(label: "b")])]
        all.sound = [question("snd", [ReviewOption(label: "DTS", losses: [loss("dialogue level")]), ReviewOption(label: "PCM", losses: [loss("night mode")])])]
        all.allLosses = [loss("chapters"), loss("dialogue level"), loss("night mode")]
        all.drift = [drift("d1"), drift("d2", 11)]
        all.keyframeStarts = ["Clip 3"]
        all.canUseMKV = true
        state = JoinReviewState(first: all)
        check(state.sections == [.pairing, .speakers, .sound, .lostDetails, .drift, .starts], "all six sections in order")
        check(state.lossesToAgree.map(\.itemID) == ["chapters", "dialogue level"], "the join's own loss and the chosen answer's loss only")
        check(state.requiredTicks == [.lostDetails, .drift, .starts] && !state.joinEnabled, "three ticks needed")
        for tick in JoinReviewTick.allCases { state.setTick(tick, on: true) }
        check(state.joinEnabled && state.approval?.drift.count == 2, "all ticked, Join on")
        check(!state.returnApproves, "Return never approves with ticks needed, even when ticked")

        // Ticks clear when their list changes (D-113).
        let request = state.answer("snd", option: 1)
        check(request != nil && !state.ticks.contains(.lostDetails), "changing an answer that changes the lost list clears that tick")
        check(state.ticks.contains(.drift) && state.ticks.contains(.starts), "the other ticks stay while their lists are unchanged")
        check(state.lossesToAgree.map(\.itemID) == ["chapters", "night mode"], "the other answer's loss is listed")
        state.setTick(.lostDetails, on: true)
        // A same-list answer keeps the tick.
        var same = JoinReviewCheck(); same.allLosses = [loss("chapters")]
        same.pairing = [question("pair", [ReviewOption(label: "a"), ReviewOption(label: "b")])]
        state = JoinReviewState(first: same)
        state.setTick(.lostDetails, on: true)
        let seq = state.answer("pair", option: 1)
        check(state.ticks.contains(.lostDetails), "an answer that leaves the list alone keeps the tick")
        // A new result with a different drift list clears the drift tick; with the same list keeps it.
        var driftState = JoinReviewState(first: driftAsk)
        driftState.setTick(.drift, on: true)
        let r1 = driftState.recheck()
        var changed = driftAsk; changed.drift = [drift("d1"), drift("d9")]
        check(driftState.receive(changed, sequence: r1) && !driftState.ticks.contains(.drift), "a new drift list clears the tick")
        driftState.setTick(.drift, on: true)
        let r2 = driftState.recheck()
        check(driftState.receive(changed, sequence: r2) && driftState.ticks.contains(.drift), "the same drift list keeps the tick")
        // A result that removes the drift removes the tick requirement too.
        let r3 = driftState.recheck()
        check(driftState.receive(JoinReviewCheck(), sequence: r3) && driftState.ticks.isEmpty && driftState.sections.isEmpty, "a clean result removes the section and the tick")

        // Stale results are ignored.
        _ = seq
        var racing = JoinReviewState(first: all)
        let first = racing.answer("snd", option: 1)!
        let second = racing.answer("snd", option: 0)!
        var staleResult = all; staleResult.refusal = "old problem"
        check(!racing.receive(staleResult, sequence: first) && racing.check.refusal == nil && racing.isChecking, "an older result is ignored")
        check(racing.receive(all, sequence: second) && !racing.isChecking, "the latest result is taken")
        check(!racing.receive(staleResult, sequence: second) && !racing.receive(staleResult, sequence: 1), "a result is taken once; an old one never")
        check(!racing.receive(staleResult, sequence: second + 5), "a result for a request never made is ignored")

        // Answers carry over to a new check when the question and position are still there, else go back to the preselected one.
        var carry = JoinReviewState(first: all)
        _ = carry.answer("pair", option: 1)
        var smaller = all; smaller.pairing = [question("pair", [ReviewOption(label: "only")])]
        check(carry.receive(smaller, sequence: 2) && carry.selected("pair") == 0, "a position that is gone falls back")
        var moved = JoinReviewState(first: all)
        _ = moved.answer("spk", option: 1)
        check(moved.receive(all, sequence: 2) && moved.selected("spk") == 1, "an answer that is still there is kept")

        // An answer keeps its MEANING when the next check lists the answers in another order (review M-1): the chosen format is the same
        // format wherever it now is, and an answer the person never touched follows the new recommendation.
        var formats = JoinReviewCheck(); formats.sound = [question("fmt", [ReviewOption(label: "AC-3", reference: 1), ReviewOption(label: "FLAC", reference: 2), ReviewOption(label: "PCM", reference: 3)])]
        var reordered = JoinReviewState(first: formats)
        _ = reordered.answer("fmt", option: 1)
        var shuffled = formats; shuffled.sound = [question("fmt", [ReviewOption(label: "PCM", reference: 3), ReviewOption(label: "AC-3", reference: 1), ReviewOption(label: "FLAC", reference: 2)])]
        check(reordered.receive(shuffled, sequence: 2) && reordered.selected("fmt") == 2 && shuffled.sound[0].options[2].reference == 2, "a re-ordered list keeps the chosen format (was position 1, now position 2, still FLAC)")
        var dropped = formats; dropped.sound = [question("fmt", [ReviewOption(label: "AC-3", reference: 1), ReviewOption(label: "PCM", reference: 3)])]
        var gone = JoinReviewState(first: formats)
        _ = gone.answer("fmt", option: 1)
        check(gone.receive(dropped, sequence: 2) && gone.selected("fmt") == 0, "a format that is no longer offered falls back to the preselected one")
        var untouched = JoinReviewState(first: formats)
        var better = formats; better.sound = [ReviewQuestion(id: "fmt", prompt: "fmt", options: [ReviewOption(label: "AC-3", reference: 1), ReviewOption(label: "FLAC", reference: 2)], recommended: 1, preselected: 1)]
        _ = untouched.recheck()
        check(untouched.receive(better, sequence: 2) && untouched.selected("fmt") == 1, "an answer the person never changed follows the new recommendation")

        // Notices that a track is left out are shown and agreed with the lost details, but are never sent as agreed items (build 102, J9).
        var notices = JoinReviewCheck(); notices.leftOut = ["Subtitle track 3 is left out."]
        var leftState = JoinReviewState(first: notices)
        check(leftState.sections == [.lostDetails] && leftState.requiredTicks == [.lostDetails] && !leftState.joinEnabled, "a left-out notice needs the tick")
        check(leftState.needsWindow, "a left-out notice needs the window")
        leftState.setTick(.lostDetails, on: true)
        check(leftState.joinEnabled && leftState.approval?.losses.isEmpty == true && leftState.ticks.contains(.lostDetails), "ticked: Join is on and no item is sent")
        var changedNotice = notices; changedNotice.leftOut = ["Subtitle track 4 is left out."]
        let askedNotice = leftState.recheck()
        check(leftState.receive(changedNotice, sequence: askedNotice) && !leftState.ticks.contains(.lostDetails), "a changed notice clears the tick")

        // The window opens only for something to answer, tick or read as a block; a "keep with a warning" drift alone starts the join.
        var warning = JoinReviewCheck(); warning.driftMode = "keep"; warning.drift = [drift("d1")]
        let warningState = JoinReviewState(first: warning)
        check(warningState.sections == [.drift] && !warningState.needsWindow && warningState.joinEnabled && warningState.requiredTicks.isEmpty, "a keep warning alone needs no window")
        check(warningState.driftWarnings.count == 1, "the warning is still said")
        var asking = warning; asking.driftMode = "ask"
        check(JoinReviewState(first: asking).needsWindow, "an ask-each-time drift needs the window")
        var neverItem = JoinReviewCheck(); neverItem.allLosses = [{ var made = loss("v", kind: "video-units"); made.approvable = false; return made }()]
        let neverState = JoinReviewState(first: neverItem)
        check(!neverState.neverAgreeable.isEmpty && neverState.needsWindow && !neverState.joinEnabled, "a detail that can never be agreed shows the window with Join off")
        check(!JoinReviewState(first: JoinReviewCheck()).needsWindow, "nothing to ask: no window")
        var oneQuestion = JoinReviewCheck(); oneQuestion.sound = [question("snd", [ReviewOption(label: "a")])]
        check(JoinReviewState(first: oneQuestion).needsWindow, "a question needs the window")

        // Titles and labels exist.
        check(JoinReviewSection.allCases.allSatisfy { !$0.title.isEmpty } && JoinReviewTick.allCases.allSatisfy { !$0.label.isEmpty }, "words")
        check(JoinReviewTick.lostDetails.section == .lostDetails && JoinReviewTick.drift.section == .drift && JoinReviewTick.starts.section == .starts, "tick sections")
        _ = empty.recheck()
        check(empty.isChecking && !empty.joinEnabled, "recheck waits")

        // Report.
        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
