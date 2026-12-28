// Fixed cases for the review window's glue (src/apple/JoinReviewBuilder.swift): worker findings in, window questions out, and the answers back
// into the job. Canned worker lines, no window. Prints FAILED lines, then DONE.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with JoinReviewBuilder.swift, JoinReview.swift, JoinChecking.swift, JoinAudioChoice.swift, JoinSoundDrift.swift, LossNotice.swift and
// SettingsStore.swift by tests/test_join_review_builder.py.
import Foundation

/// The same shape as the app's entry in TrimPlayer.swift (that file needs the whole window code, so the check declares its own).
struct JoinClip: Identifiable, Hashable {
    let id = UUID()
    let url: URL
}

/// Canned worker answers: each call takes the next one and remembers the arguments it was given.
@MainActor final class Script {
    var replies: [JoinWorkerResult]
    var calls: [[String]] = []
    init(_ replies: [JoinWorkerResult]) { self.replies = replies }
    var runner: JoinWorkerRunner { { [self] arguments, _ in calls.append(arguments); return replies.isEmpty ? JoinWorkerResult(succeeded: false, lines: []) : replies.removeFirst() } }
}

@main
struct JoinReviewBuilderCheck {
    /// A worker reply holding one comparison line.
    static func answer(_ json: String) -> JoinWorkerResult { JoinWorkerResult(succeeded: true, lines: ["Comparing…", "MEEDYA_JOIN_CHECK=" + json]) }

    /// A request for two clips with the given options.
    static func request(_ extra: [String: Any] = [:]) -> JoinRequest {
        let clips = [JoinClip(url: URL(fileURLWithPath: "/a.mkv")), JoinClip(url: URL(fileURLWithPath: "/b.mkv"))]
        var options: [String: Any] = ["destination": "/out/j.mkv", "auroDetected": [[], []], "auroUnchecked": [[], []], "mp4OverLimit": "ask"]
        options.merge(extra) { _, new in new }
        return JoinRequest(clips: clips, ranges: [:], unit: "time", auro: [:], format: "mp4", folder: nil, typedName: nil,
                           outputFolder: URL(fileURLWithPath: "/out"), outputName: "j.mp4", beside: false, protectsUnchecked: true, options: options)
    }

    /// The context the app uses.
    static func context(over: String = "ask", format: String = "mp4") -> JoinReviewBuilder.Context {
        JoinReviewBuilder.Context(setting: nil, clipNames: ["a.mkv", "b.mkv"], format: format, overMode: over)
    }

    /// One answer of the worker with its own losses and drift.
    static func option(_ reference: Int, _ title: String, recommended: Bool, losses: String = "[]", drift: String = "[]") -> String {
        #"{"reference":\#(reference),"title":"\#(title)","summary":"s","button":"b","detail":"d","recommended":\#(recommended),"losses":\#(losses),"drift":\#(drift)}"#
    }

    /// One loss item.
    static func lossJSON(_ id: String, file: String = "a.mkv") -> String { #"{"id":"\#(id)","file":"\#(file)","kind":"other","detail":"\#(id)"}"# }

    /// One drift item.
    static func driftJSON(_ id: String, ms: Int = 30) -> String { #"{"id":"\#(id)","text":"Clip 2 may be \#(ms) ms early","ms":\#(ms)}"# }

    @MainActor static func main() async {
        var failures = 0
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        let pairingJSON = #"{"ready":true,"differences":[],"options":[],"pairing":{"clips":["a.mkv","b.mkv"],"rows":[{"type":"audio","label":"English","template":[0,1],"cells":[{"selected":1,"choices":[{"index":-1,"label":"Silence"},{"index":1,"label":"English 5.1"}]},{"selected":-1,"choices":[{"index":-1,"label":"Silence"},{"index":2,"label":"English stereo"}]}]}]}}"#
        let checkedJSON = #"{"ready":true,"differences":[],"options":[]}"#

        // 1. Pairing: the worker's table is kept, its suggestion is checked once, and the window opens with the pairing questions.
        var script = Script([answer(pairingJSON), answer(checkedJSON), answer(checkedJSON)])
        var driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        var first = JoinReviewCheck()
        switch await driver.begin() {
        case .opened(let opened): first = opened
        case .refused: check(false, "a pairing join opens")
        }
        check(script.calls.count == 2 && !script.calls[0][1].contains("layout") && script.calls[1][1].contains("layout"), "the suggestion is checked once with the layout")
        check(first.pairing.count == 2 && first.pairing[0].group == "Audio: English" && first.pairing[0].prompt == "Clip 1: a.mkv", "one question for each clip of the track")
        check(first.pairing[0].preselected == 1 && first.pairing[0].recommended == 1 && first.pairing[1].preselected == 0, "the suggestion is chosen and recommended")
        var state = JoinReviewState(first: first)
        check(state.needsWindow && state.sections == [.pairing] && state.returnApproves, "pairing alone: the window, Return approves the suggestion")
        // Answering the pairing runs the worker again with the new layout; the sound is not asked again for the same pairing.
        let sequence = state.answer(JoinReviewBuilder.pairingID(row: 0, clip: 1), option: 1)
        check(sequence == 2 && !state.returnApproves && state.isChecking, "an answer asks for a check")
        if case .check(let again) = await driver.recheck(answers: state.answers) { check(state.receive(again, sequence: sequence ?? 0) && !state.isChecking, "the new check is taken") } else { check(false, "the recheck runs") }
        check(script.calls.count == 3 && script.calls[2][1].contains("2"), "the new pairing went to the worker")
        check(driver.workerRuns == 3, "three worker runs so far")
        // A frozen answer carries the chosen layout.
        if let frozen = driver.finish(state: state), let layout = frozen.options["layout"] as? [[String: Any]] {
            check((layout[0]["cells"] as? [Int]) == [1, 2], "the chosen pairing is sent")
        } else { check(false, "Join is on, so the job's answers exist") }

        // 2. Speakers: the first comparison is complete; no second run, "keep" is the answer unless the person changes it.
        let speakersJSON = #"{"ready":true,"differences":[],"options":[],"askSpeakers":true,"matrixStereo":["a.mkv, audio track 1"]}"#
        script = Script([answer(speakersJSON), answer(speakersJSON), answer(speakersJSON)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { first = opened } else { check(false, "speakers open") }
        check(script.calls.count == 1, "a speaker question needs no second comparison")
        check(first.speakers.count == 1 && first.speakers[0].recommended == 0 && first.speakers[0].note.contains("Approximate surround"), "the speaker question names the matrix tracks")
        state = JoinReviewState(first: first)
        check(driver.finish(state: state)?.options["speakers"] as? String == "keep", "keep is sent when nothing was changed")
        let speakerSequence = state.answer(JoinReviewBuilder.speakersID, option: 1) ?? 0
        if case .check(let mixed) = await driver.recheck(answers: state.answers) { _ = state.receive(mixed, sequence: speakerSequence) } else { check(false, "the speaker recheck runs") }
        check(script.calls.count == 2 && script.calls[1][1].contains("\"speakers\":\"mix\""), "the speaker answer goes to the worker")
        check(driver.finish(state: state)?.options["speakers"] as? String == "mix", "mix is sent")
        // A repeat of the same answers asks the worker nothing.
        _ = await driver.recheck(answers: state.answers)
        check(script.calls.count == 2, "the same answers do not run the worker again")

        // 3. One differing sound: the answers carry their own losses and drift; the chosen answer decides what is agreed.
        let soundJSON = #"{"ready":false,"differences":["Not offered: FLAC is for MKV only"],"options":["# + option(0, "Match clip 1", recommended: true, losses: "[" + lossJSON("night") + "]", drift: "[" + driftJSON("d1") + "]") + "," + option(-1, "Lossless PCM", recommended: false, losses: "[" + lossJSON("pcm") + "]") + #"],"losses":["# + lossJSON("night") + "," + lossJSON("pcm") + "," + lossJSON("chapters") + #"]}"#
        script = Script([answer(soundJSON)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { first = opened } else { check(false, "sound opens") }
        check(first.sound.count == 1 && first.sound[0].id == JoinReviewBuilder.soundID && first.sound[0].options.count == 2, "one sound question")
        check(first.sound[0].note.contains("FLAC is for MKV only") && first.sound[0].recommended == 0, "the reason a choice is missing is shown")
        check(first.drift.map(\.id) == ["d1"] && first.driftMode == "ask" && first.canUseMKV, "the recommended answer's drift, and Use MKV for MP4")
        state = JoinReviewState(first: first)
        check(Set(state.lossesToAgree.map(\.itemID)) == ["night", "chapters"], "the join's own losses and the chosen answer's only")
        check(state.requiredTicks == [.lostDetails, .drift] && !state.joinEnabled && driver.finish(state: state) == nil, "ticks are needed; no job until they are given")
        state.setTick(.lostDetails, on: true); state.setTick(.drift, on: true)
        var frozen = driver.finish(state: state)
        check(frozen?.options["convertAudioTo"] as? Int == 0, "the chosen answer is converted to")
        check((frozen?.options["acceptedLosses"] as? [String]).map { Set($0) } == ["night", "chapters"], "exactly the ticked losses are agreed")
        check(frozen?.options["agreedDrift"] as? [String] == ["d1"] && frozen?.options["acceptDetailLoss"] as? Bool == true && frozen?.options["allowPlainChapters"] as? Bool == true, "drift and the flags")
        // Choosing the other answer changes the losses and the drift, clears the ticks, and needs no worker run.
        let soundSequence = state.answer(JoinReviewBuilder.soundID, option: 1) ?? 0
        check(!state.ticks.contains(.lostDetails), "a changed answer clears the loss tick at once")
        if case .check(let pcm) = await driver.recheck(answers: state.answers) {
            check(state.receive(pcm, sequence: soundSequence) && pcm.drift.isEmpty && state.lossesToAgree.map(\.itemID).contains("pcm") && !state.lossesToAgree.map(\.itemID).contains("night"), "the other answer's losses and no drift")
        } else { check(false, "the sound recheck runs") }
        check(script.calls.count == 1, "a sound answer does not run the worker again")
        state.setTick(.lostDetails, on: true)
        frozen = driver.finish(state: state)
        check(frozen?.options["convertAudioTo"] as? Int == -1 && frozen?.options["agreedDrift"] == nil, "the new answer is sent, with no drift agreement")
        check(!state.returnApproves, "Return does not approve a non-recommended answer")

        // 4. Two differing tracks: one question each, and the job names each track's answer.
        let tracksJSON = #"{"ready":false,"differences":[],"options":[],"tracks":[{"output":1,"label":"Audio track 1 · English","options":["# + option(0, "A", recommended: true) + "," + option(3, "B", recommended: false) + #"]},{"output":2,"label":"Audio track 2 · German","options":["# + option(1, "C", recommended: false) + "," + option(2, "D", recommended: true) + #"]}]}"#
        script = Script([answer(tracksJSON)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { first = opened } else { check(false, "tracks open") }
        check(first.sound.map(\.id) == ["sound:1", "sound:2"], "one question for each differing track")
        state = JoinReviewState(first: first)
        check(state.returnApproves, "both recommended")
        frozen = driver.finish(state: state)
        check((frozen?.options["convertAudioTracks"] as? [String: Int]) == ["1": 0, "2": 2] && frozen?.options["convertAudioTo"] == nil, "per-track answers")

        // 5. Starts that move, and the clip numbers that go into the job.
        let startsJSON = #"{"ready":true,"differences":[],"options":[],"starts":[{"clip":1,"message":"Starts 1 s earlier","ask":true},{"clip":0,"message":"Exact","ask":false},{"clip":9,"message":"stray","ask":true}]}"#
        script = Script([answer(startsJSON)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { first = opened } else { check(false, "starts open") }
        check(first.keyframeStarts == ["b.mkv: Starts 1 s earlier"], "the start note names the clip; a stray clip is ignored")
        state = JoinReviewState(first: first)
        check(driver.finish(state: state) == nil, "not agreed yet")
        state.setTick(.starts, on: true)
        check(driver.finish(state: state)?.keyframeClips == [1], "the agreed clip goes into the job")

        // 6. An older worker: only notices, no items. They are agreed with the tick, and no id list is sent.
        let oldJSON = #"{"ready":true,"differences":[],"options":[],"notices":["Chapter names are left out."]}"#
        script = Script([answer(oldJSON)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { first = opened } else { check(false, "old worker opens") }
        check(first.leftOut == ["Chapter names are left out."] && first.allLosses.isEmpty, "the notices are the left-out lines")
        state = JoinReviewState(first: first)
        state.setTick(.lostDetails, on: true)
        frozen = driver.finish(state: state)
        check(frozen?.options["acceptDetailLoss"] as? Bool == true && frozen?.options["acceptedLosses"] == nil, "the two flags only")
        // A newer worker's "is left out" notices are shown but never sent as items.
        let newJSON = #"{"ready":true,"differences":[],"options":[],"notices":["Subtitle track 3 is left out.","Other"],"losses":[]}"#
        script = Script([answer(newJSON)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { first = opened } else { check(false, "new worker opens") }
        check(first.leftOut == ["Subtitle track 3 is left out."], "only the left-out notices")
        state = JoinReviewState(first: first); state.setTick(.lostDetails, on: true)
        check((driver.finish(state: state)?.options["acceptedLosses"] as? [String]) == [], "no item is agreed for a notice")

        // The formats that keep every detail are named with the lost details, only when the worker said so.
        script = Script([answer(#"{"ready":true,"differences":[],"options":[],"losses":["# + lossJSON("chapters") + #"],"keepsAll":["mkv"]}"#)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { first = opened } else { check(false, "keepsAll opens") }
        check(first.switchLine == LossNotice.joinSwitchLine(keepsAll: ["mkv"]) && !first.switchLine.isEmpty, "the other formats are named")
        script = Script([answer(#"{"ready":true,"differences":[],"options":[],"losses":["# + lossJSON("chapters") + #"]}"#)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { first = opened } else { check(false, "no keepsAll opens") }
        check(first.switchLine.isEmpty, "nothing is said when the worker named no format")

        // 7. Nothing to ask: no window; a ready join with a keep warning only warns.
        script = Script([answer(checkedJSON)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { state = JoinReviewState(first: opened) }
        check(!state.needsWindow && driver.finish(state: state) != nil, "a join with nothing to ask goes straight on")
        let keepJSON = #"{"ready":true,"differences":[],"options":[],"drift":{"mode":"keep","limit":5,"items":["# + driftJSON("k1") + #"]}}"#
        script = Script([answer(keepJSON)])
        driver = JoinReviewDriver(request: request(["mp4OverLimit": "keep"]), runner: script.runner, context: context(over: "keep"))
        if case .opened(let opened) = await driver.begin() { state = JoinReviewState(first: opened) }
        check(!state.needsWindow && state.driftWarnings.count == 1 && driver.finish(state: state)?.options["agreedDrift"] == nil, "a kept drift is a warning, not an agreement")

        // 8. Refusals: at the start, and after an answer.
        script = Script([JoinWorkerResult(succeeded: false, lines: ["boom"])])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .refused(let refusal) = await driver.begin() { check(refusal.reason == "boom", "a failed first check is refused") } else { check(false, "a failed first check is refused") }
        script = Script([answer(speakersJSON), JoinWorkerResult(succeeded: false, lines: ["#MEEDYA_JOIN_REFUSED#"])])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { state = JoinReviewState(first: opened) }
        let refusedSequence = state.answer(JoinReviewBuilder.speakersID, option: 1) ?? 0
        if case .refused = await driver.recheck(answers: state.answers) { check(refusedSequence > 0, "a refusal after an answer is reported") } else { check(false, "a refusal after an answer is reported") }

        // 8b. After a pairing change the worker's new result still carries the speaker question and says the drive is too full: the review
        // must refuse it the way the first comparison would, never allow Join (b111, S3).
        let fullJSON = #"{"ready":true,"differences":[],"options":[],"askSpeakers":true,"matrixStereo":[],"space":{"needed":9,"free":1,"finished":9,"enough":false,"message":"The drive is too full."}}"#
        script = Script([answer(pairingJSON), answer(#"{"ready":true,"differences":[],"options":[]}"#), answer(fullJSON)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() {
            state = JoinReviewState(first: opened)
            _ = state.answer(opened.pairing[0].id, option: 0)
            if case .refused(let refusal) = await driver.recheck(answers: state.answers) { check(refusal.reason.contains("too full"), "the full drive is said") } else { check(false, "a recheck that carries the speaker question and a full drive is refused") }
        } else { check(false, "the pairing review opens") }

        // 9. Pure helpers.
        check(JoinReviewBuilder.speakers(answers: [:]) == nil && JoinReviewBuilder.speakers(answers: ["speakers": 1]) == "mix" && JoinReviewBuilder.speakers(answers: ["speakers": 0]) == "keep", "the speaker words")
        check(JoinReviewBuilder.trackID(2) == "sound:2" && JoinReviewBuilder.pairingID(row: 1, clip: 2) == "pairing:1:2", "stable ids")

        // 9. The window's loop (as JoinReviewModel.pump runs it): a sound answer that moves when the list is re-ordered is checked once more, so the
        // drift shown, the tick asked for and the job all belong to the answer that is chosen (the FLAC answer has drift; the Upmix answer re-orders the list).
        func reply(_ options: String) -> String { #"{"ready":false,"differences":[],"askSpeakers":true,"options":["# + options + #"],"losses":[]}"# }
        let keep = reply(option(0, "AAC", recommended: true) + "," + option(-2, "FLAC", recommended: false, drift: "[" + driftJSON("flac-keep") + "]") + "," + option(-1, "PCM", recommended: false))
        let mix = reply(option(1, "AC3", recommended: true) + "," + option(0, "AAC", recommended: false) + "," + option(-2, "FLAC", recommended: false, drift: "[" + driftJSON("flac-mix") + "]") + "," + option(-1, "PCM", recommended: false))
        script = Script([answer(keep), answer(mix)])
        driver = JoinReviewDriver(request: request(), runner: script.runner, context: context())
        if case .opened(let opened) = await driver.begin() { state = JoinReviewState(first: opened) }
        /// Runs the window's loop for one asked-for check, then every extra check it asks for.
        func pump(_ asked: Int) async {
            var next: Int? = asked
            while next != nil, state.isChecking {
                let sequence = state.requested, sent = state.answers
                if case .check(let found) = await driver.recheck(answers: sent) { _ = state.receive(found, sequence: sequence, sent: sent) }
                next = state.isChecking ? sequence : nil
            }
        }
        await pump(state.answer("sound", option: 1)!)
        await pump(state.answer(JoinReviewBuilder.speakersID, option: 1)!)
        let chosenWords = state.selected("sound").map { state.check.sound[0].options[$0].label } ?? ""
        check(chosenWords.contains("FLAC"), "the FLAC answer is still the chosen one")
        check(state.check.drift.map(\.id) == ["flac-mix"], "the drift shown is the chosen answer's own")
        check(!state.requiredTicks.isEmpty && !state.joinEnabled, "the drift needs its tick before Join")
        check(script.calls.count == 2, "the worker was asked only for the speaker change")

        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
