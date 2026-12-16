// Checks the Stereoscopic menu rules (src/apple/StereoChoice.swift) with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/StereoChoice.swift by tests/test_stereo_choice.py. Prints "FAIL: ..." lines, then PASSED or FAILED;
// exits non-zero only when a check failed.
import Foundation // exit(), JSONDecoder

/// The check program.
@main
struct StereoChoiceCheck {
    /// Runs every case and exits with the result.
    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check: prints a FAIL line and counts a failure when the two values differ.
        func expect<T: Equatable>(_ got: T, _ want: T, _ name: String) {
            // Print the failure with both values and count it.
            if got != want { print("FAIL: \(name): got \(got), wanted \(want)"); failures += 1 }
        }
        // The worker's answer for a frame-packed MKV: right eye first is refused into MP4 and MOV, WebM refuses everything.
        let rightText = "Right eye first cannot go in MP4 or MOV."
        // The WebM reason.
        let webm = "A WebM copy keeps the 3D marking as it is."
        // The same shape as the worker's JSON.
        let json = """
        {"kind":"frame-packed","layout":"left_right","leftFirst":true,"choiceErrors":{
          "off":{"MKV":"","MP4":"","MOV":"","WEBM":"\(webm)"},
          "left_right":{"MKV":"","MP4":"","MOV":"","WEBM":"\(webm)"},
          "right_left":{"MKV":"","MP4":"\(rightText)","MOV":"\(rightText)","WEBM":"\(webm)"},
          "top_bottom":{"MKV":"","MP4":"","MOV":"","WEBM":"\(webm)"},
          "bottom_top":{"MKV":"","MP4":"\(rightText)","MOV":"\(rightText)","WEBM":"\(webm)"}}}
        """
        // The decoding is part of what is checked.
        guard let info = try? JSONDecoder().decode(StereoInfo.self, from: Data(json.utf8)) else { print("FAIL: decode"); exit(1) }
        // The kind came through.
        expect(info.kind, "frame-packed", "kind decoded")
        // Allowed and refused items, per format.
        expect(StereoChoice.reason("auto", info: info, format: "MP4"), nil, "auto always allowed")
        // A left-eye-first layout is allowed into MP4.
        expect(StereoChoice.reason("left_right", info: info, format: "MP4"), nil, "left_right into MP4")
        // Right eye first is allowed into MKV.
        expect(StereoChoice.reason("right_left", info: info, format: "MKV"), nil, "right_left into MKV")
        // Right eye first into MP4 gives the worker's exact text.
        expect(StereoChoice.reason("right_left", info: info, format: "MP4"), rightText, "right_left into MP4 gives the worker's text")
        // Capitals of the format name do not matter.
        expect(StereoChoice.reason("right_left", info: info, format: "mov"), rightText, "format name capitals do not matter")
        // WebM refuses.
        expect(StereoChoice.reason("top_bottom", info: info, format: "WebM"), webm, "WebM refuses")
        // A format the worker did not list is refused with a plain reason, never allowed by guess.
        expect(StereoChoice.reason("left_right", info: info, format: "M4A")?.isEmpty == false, true, "unlisted format refused")
        // The audio format's reason says it has no picture; it does not blame an old worker (#469).
        expect(StereoChoice.reason("left_right", info: info, format: "M4A")?.contains("no picture"), true, "audio format says it holds no picture")
        // A format that is not known to be sound-only, with no answer from the worker, gets a neutral reason, never "no picture" (#475 f).
        let unknown = StereoChoice.reason("left_right", info: info, format: "AVI")
        // It is a reason.
        expect(unknown?.isEmpty == false, true, "unlisted video format refused")
        // It does not claim the format holds no picture.
        expect(unknown?.contains("no picture"), false, "unlisted video format is not said to hold no picture")
        // It is neutral.
        expect(unknown?.contains("not available for this file"), true, "unlisted video format gets the neutral reason")
        // Every sound-only format still says it holds no picture, whatever the capitals.
        for name in ["M4A", "mp3", "Ogg", "FLAC"] {
            // The sound-only wording.
            expect(StereoChoice.reason("off", info: info, format: name)?.contains("no picture"), true, "\(name) holds no picture")
        }
        // Off is offered only for frame-packed files, or when it is already chosen.
        expect(StereoChoice.isOffered("off", info: info, current: "auto"), true, "off offered when frame-packed")
        // A file with no 3D marking.
        let flat = StereoInfo(kind: "none", layout: nil, leftFirst: nil, choiceErrors: [:])
        // Off is hidden for it.
        expect(StereoChoice.isOffered("off", info: flat, current: "auto"), false, "off hidden when not packed")
        // But kept when it is the current choice.
        expect(StereoChoice.isOffered("off", info: flat, current: "off"), true, "off kept when chosen")
        // Layouts can mark an unmarked video.
        expect(StereoChoice.isOffered("left_right", info: flat, current: "auto"), true, "layouts offered on an unmarked video")
        // Two-view video turns the whole menu off.
        let two = StereoInfo(kind: "two-view", layout: nil, leftFirst: nil,
                             choiceErrors: ["left_right": ["MP4": "Separate picture for each eye."]])
        // The worker's reason is used when there is one.
        expect(StereoChoice.menuDisabledReason(info: two, format: "MP4"), "Separate picture for each eye.", "two-view reason from worker")
        // A fallback reason exists when the worker gave none for this format.
        expect(StereoChoice.menuDisabledReason(info: two, format: "MKV")?.isEmpty == false, true, "two-view fallback reason")
        // A header that says two views over one eye only (#478): Off is offered and used, the layouts are refused with the worker's words, the menu stays on.
        let oneEye = StereoInfo(kind: "header-only", layout: "block_lr", leftFirst: nil,
                                choiceErrors: ["off": ["MKV": "", "MP4": "Only in MKV."], "left_right": ["MKV": "Only Off or Auto."]])
        // Off is offered although the file is not frame-packed.
        expect(StereoChoice.isOffered("off", info: oneEye, current: "auto"), true, "off offered for a header with one eye")
        // The menu as a whole is not switched off.
        expect(StereoChoice.menuDisabledReason(info: oneEye, format: "MKV"), nil, "header-only menu stays on")
        // Off into MKV is sent.
        expect(StereoChoice.resolve(choice: "off", info: oneEye, format: "MKV", fileName: "a.mkv").send, "off", "off sent for MKV")
        // A layout is set back to Auto with the worker's words.
        expect(StereoChoice.resolve(choice: "left_right", info: oneEye, format: "MKV", fileName: "a.mkv").send, nil, "layout not sent")
        // A frame-packed file keeps its menu on.
        expect(StereoChoice.menuDisabledReason(info: info, format: "MP4"), nil, "frame-packed menu stays on")
        // Menu shown only for video with an answer from the worker.
        expect(StereoChoice.isShown(info: info, hasMotionVideo: true, outputIsAudio: false), true, "shown for video")
        // Not for a file without pictures.
        expect(StereoChoice.isShown(info: info, hasMotionVideo: false, outputIsAudio: false), false, "hidden without pictures")
        // Not for an audio output.
        expect(StereoChoice.isShown(info: info, hasMotionVideo: true, outputIsAudio: true), false, "hidden for audio output")
        // Not for an older worker.
        expect(StereoChoice.isShown(info: nil, hasMotionVideo: true, outputIsAudio: false), false, "hidden for an older worker")
        // What is sent: nothing for Auto or missing.
        expect(StereoChoice.resolve(choice: nil, info: info, format: "MP4", fileName: "a.mkv"), .init(send: nil, fallbackNote: nil), "missing is Auto")
        // Auto sends nothing.
        expect(StereoChoice.resolve(choice: "auto", info: info, format: "MP4", fileName: "a.mkv"), .init(send: nil, fallbackNote: nil), "auto sends nothing")
        // An allowed choice is sent.
        expect(StereoChoice.resolve(choice: "left_right", info: info, format: "MP4", fileName: "a.mkv").send, "left_right", "allowed is sent")
        // A refused choice becomes Auto with a note.
        let refused = StereoChoice.resolve(choice: "right_left", info: info, format: "MP4", fileName: "a.mkv")
        // Not sent.
        expect(refused.send, nil, "refused is not sent")
        // The note carries the worker's words and says it fell back.
        expect(refused.fallbackNote?.contains(rightText) == true && refused.fallbackNote?.contains("back to Auto") == true, true, "refusal says so")
        // With no worker answer nothing is sent.
        expect(StereoChoice.resolve(choice: "left_right", info: nil, format: "MP4", fileName: "a.mkv").send, nil, "no worker answer is not sent")
        // Row summary: nothing for a missing choice.
        expect(StereoChoice.rowPhrase(nil), nil, "row silent for missing")
        // Nothing for Auto.
        expect(StereoChoice.rowPhrase("auto"), nil, "row silent for auto")
        // A phrase for a real choice.
        expect(StereoChoice.rowPhrase("top_bottom"), "3D: Top and bottom (left eye first)", "row phrase")
        // Titles and the job key.
        expect(StereoChoice.title("right_left"), "Side by side (right eye first)", "title")
        // The key the worker reads.
        expect(StereoChoice.jobKey, "stereoscopic", "job key")
        // Six values.
        expect(StereoChoice.all.count, 6, "six values")
        // Result line.
        // The 3D word for output names (#451): off by default, and only for an unchanged 3D marking.
        let wordInfo = StereoInfo(kind: "frame-packed", layout: "left_right", leftFirst: true, choiceErrors: [:], nameWord: "HSBS")
        expect(ThreeDNameWordSetting.word(info: wordInfo, choice: nil, fileName: "Film.mkv", on: false), "", "word is off by default")
        expect(ThreeDNameWordSetting.word(info: wordInfo, choice: nil, fileName: "Film.mkv", on: true), ".3D.HSBS", "word added when on")
        expect(ThreeDNameWordSetting.word(info: wordInfo, choice: "auto", fileName: "Film.mkv", on: true), ".3D.HSBS", "auto keeps the word")
        expect(ThreeDNameWordSetting.word(info: wordInfo, choice: "off", fileName: "Film.mkv", on: true), "", "a Stereoscopic choice drops the word")
        expect(ThreeDNameWordSetting.word(info: wordInfo, choice: nil, fileName: "Film.3D.HSBS.mkv", on: true), "", "name already says 3D")
        expect(ThreeDNameWordSetting.word(info: nil, choice: nil, fileName: "Film.mkv", on: true), "", "no facts, no word")
        expect(ThreeDNameWordSetting.word(info: StereoInfo(kind: "none", layout: nil, leftFirst: nil, choiceErrors: [:]),
                                          choice: nil, fileName: "Film.mkv", on: true), "", "a flat file gets no word")
        print(failures == 0 ? "PASSED" : "FAILED")
        // Non-zero exit on any failure.
        exit(failures == 0 ? 0 : 1)
    }
}
