// The per-file Stereoscopic choice in the Queue options (issue #447, package P6b, decisions D-280, D-287, D-290).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure rules. Nothing here draws a window or reads a setting: the inputs are plain values and the outputs are plain
// values, so tests/stereo_choice_check.swift can run it with no window (built by tests/test_stereo_choice.py).
//
// The app does no 3D checking of its own. The worker (src/engine/remux_helper.py, package P6a) says, for each choice and each output
// format, whether it is allowed and, if not, the exact reason. This file only reads that answer and decides what the menu
// shows, what is sent in the job, and what is said when a choice has to fall back to Auto.
import Foundation // Decodable, String

/// What the worker says about a file's 3D (the "stereo" entry of the Queue inspection).
struct StereoInfo: Decodable, Equatable {
    /// "none" (no 3D marking), "frame-packed" (both eyes in one picture), "two-view" (a separate picture for each eye) or
    /// "header-only" (the header lists two views but the parts read held one eye, so Off can clear the false label; #478) or
    /// "second-view-no-setup" (an MKV holding both eyes' pictures but not the settings to show the second eye; #480).
    let kind: String // one of the five kind words
    /// The layout the file is marked with, or nil when it has none.
    let layout: String? // nil when the file has no layout marking
    /// True when the left eye comes first, false when the right does, nil when the file does not say.
    let leftFirst: Bool? // nil when the file does not say which eye is first
    /// For each choice, for each output format (MKV, MP4, MOV, WEBM): empty when allowed, else the exact reason it is refused.
    let choiceErrors: [String: [String: String]] // choice, then format, then the reason (empty means allowed)
    /// The word Kodi and Infuse read in a file name (HSBS, FSBS, HTAB, FTAB or MVC), or empty when none is sure (#451). A worker without it sends nothing.
    var nameWord: String? = nil // used only when the Settings option is on
}

/// "Add a 3D word to output names" (Settings, Remuxing; #451, D-280 C). Off unless switched on.
enum ThreeDNameWordSetting {
    // The UserDefaults key.
    static let key = "addThreeDNameWord"
    // Whether the word is added; a missing setting counts as off.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? false }
    /// The word to put in the name, or "" for none. Input: the file's 3D facts, the person's Stereoscopic choice for the file
    /// (nil or "auto" keeps what the file says; any other choice changes the 3D marking, so no word is claimed) and whether the
    /// option is on. A name that already says it is left alone.
    static func word(info: StereoInfo?, choice: String?, fileName: String, on: Bool) -> String {
        guard on, choice == nil || choice == "auto", let word = info?.nameWord, !word.isEmpty else { return "" }
        // The name already holds the word (or a plain 3D marker the other programs read): do not repeat it.
        let upper = fileName.uppercased()
        if upper.contains(word) || upper.contains("3D") { return "" }
        return ".3D." + word
    }
}

/// The rules for the menu, grouped in one type.
enum StereoChoice {
    /// The job key the worker reads.
    static let jobKey = "stereoscopic" // the exact key name in the job JSON
    /// The choice that changes nothing; also what a missing choice means.
    static let auto = "auto" // the worker treats a missing key the same way
    /// Every value, in the order the menu shows them.
    static let all = ["auto", "off", "left_right", "right_left", "top_bottom", "bottom_top"] // menu order, Auto first

    /// The output formats that hold sound only, in the order the app lists them. This is the one list: the app's `MediaTypes.audioOutputs`
    /// points here, so the two can never differ (#476 d). Upper case, as the worker names formats.
    static let soundOnlyList = ["M4A", "MP3", "OGG", "FLAC"] // no picture, so no 3D
    /// The same formats as a set, for asking whether one of them is meant.
    static let soundOnlyFormats: Set<String> = Set(soundOnlyList) // built from the one list above

    /// The words the menu and the row summary use for one value.
    static func title(_ choice: String) -> String {
        // One plain-English title per value; anything unknown reads as Auto.
        switch choice {
        // Removes the 3D marking.
        case "off": return "Off (mark as flat 2D)"
        // Side by side, left eye first.
        case "left_right": return "Side by side (left eye first)"
        // Side by side, right eye first.
        case "right_left": return "Side by side (right eye first)"
        // One above the other, left eye first.
        case "top_bottom": return "Top and bottom (left eye first)"
        // One above the other, right eye first.
        case "bottom_top": return "Top and bottom (right eye first)"
        // Auto, and anything unknown.
        default: return "Auto (keep as the file says)"
        }
    }

    /// The short phrase for the queue row. Nil for Auto, so the row says nothing about 3D unless a choice was made.
    static func rowPhrase(_ choice: String?) -> String? {
        // Auto and a missing choice are the default and are not shown.
        guard let choice = choice, choice != auto, all.contains(choice) else { return nil }
        // "3D: " plus the menu words.
        return "3D: " + title(choice)
    }

    /// Whether the menu is shown at all: only for a video output of a file with moving pictures, and only when the worker sent its 3D answer.
    static func isShown(info: StereoInfo?, hasMotionVideo: Bool, outputIsAudio: Bool) -> Bool {
        // Audio outputs and files without pictures have no 3D; an older worker that sends no answer gets no menu.
        // True only when all three hold.
        info != nil && hasMotionVideo && !outputIsAudio
    }

    /// The reason a choice is refused for an output format, or nil when it is allowed. Auto is always allowed.
    static func reason(_ choice: String, info: StereoInfo, format: String) -> String? {
        // Auto never changes anything, so it is never refused.
        if choice == auto { return nil }
        // The worker names formats in capitals.
        guard let byFormat = info.choiceErrors[choice], let text = byFormat[format.uppercased()] else {
            // The sound-only formats hold no picture, so there is no 3D to choose (#469). Only these are said to hold no picture; any
            // other format the worker gave no answer for gets a neutral reason below (#475 f).
            if soundOnlyFormats.contains(format.uppercased()) {
                // Say so, rather than blaming an old worker.
                return "This format holds no picture, so there is no 3D to choose. Set it to Auto."
            }
            // Not known to hold no picture, and the worker gave no answer for it: neutral wording, nothing guessed.
            if info.choiceErrors[choice]?["MKV"] != nil {
                // The worker answered for the video formats but not this one.
                return "The Stereoscopic choice is not available for this file in \(format). Set it to Auto."
            }
            // An answer this worker did not give is not guessed: the item stays off, with a plain reason.
            return "This version of the worker did not say whether this choice can be used for \(format). Set it to Auto."
        }
        // Empty means allowed.
        // The worker's own words become the tooltip.
        return text.isEmpty ? nil : text
    }

    /// Whether an item is offered in the menu at all. Off is offered only for a video that holds both eyes in one picture, or
    /// whose header says two views but holds one eye (or when it is the current choice, so the menu never hides what is selected).
    static func isOffered(_ choice: String, info: StereoInfo, current: String) -> Bool {
        // Only Off is ever hidden.
        if choice != "off" { return true }
        // Off makes sense only when there is a layout to turn off.
        return info.kind == "frame-packed" || info.kind == "header-only" || current == "off"
    }

    /// The reason the whole menu is off, or nil when it can be used. For two-view video every choice has the same kind of
    /// reason, so the first one the worker gives for this format is shown.
    static func menuDisabledReason(info: StereoInfo, format: String) -> String? {
        // Only two-view video turns the whole menu off; the other refusals are per item.
        guard info.kind == "two-view" else { return nil }
        // Take the worker's own words for the first layout choice.
        return reason("left_right", info: info, format: format)
            ?? "This video holds a separate picture for each eye; its 3D is kept as it is, so the Stereoscopic choice cannot be used. Set it to Auto."
    }

    /// What goes in the job and what is said.
    struct Resolved: Equatable {
        /// The value for the job key, or nil to send nothing (Auto).
        let send: String? // nil means send no key at all
        /// A sentence for the status line when the choice had to fall back to Auto, else nil.
        let fallbackNote: String? // nil when nothing had to change
    }

    /// Decides what to send. A choice the worker refuses for this format (or for a file with no worker answer) is never sent:
    /// it becomes Auto and the person is told.
    static func resolve(choice: String?, info: StereoInfo?, format: String, fileName: String) -> Resolved {
        // Missing, empty or Auto: nothing to send.
        guard let choice = choice, !choice.isEmpty, choice != auto else { return Resolved(send: nil, fallbackNote: nil) }
        // Without the worker's answer a refused combination could be sent unseen, so fall back.
        // No answer from the worker for this file.
        guard let info = info else {
            // Say why nothing is sent.
            return Resolved(send: nil, fallbackNote: "\(fileName): the Stereoscopic choice was set back to Auto, because the file's 3D could not be read.")
        }
        // Allowed: send it.
        guard let why = reason(choice, info: info, format: format) else { return Resolved(send: choice, fallbackNote: nil) }
        // Refused: Auto, and say why in the worker's words.
        return Resolved(send: nil, fallbackNote: "\(fileName): the Stereoscopic choice \"\(title(choice))\" was set back to Auto for \(format). \(why)")
    }
}
