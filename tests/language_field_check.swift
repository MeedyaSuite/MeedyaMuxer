// Checks the Language box's suggestions and its labelled button, with no window shown (#367, D-220).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_language_field.py with the chapter editor's Swift files as main.swift. Nothing is ordered front,
// nothing is typed by a person and no preference file is written. Argument 1 is a file holding the worker's
// `--language-tags` reply. Modes:
//   rank LISTS    the rows suggested for what is typed (pure function, no window)
//   model LISTS   the list's keys (Down, Up, Return, Escape) and the box's delegate, with no window
//   layout LISTS  the real Language box hosted in a window that is never shown: its text box and the room for its
//                 "Choose…" button. With MEEDYA_LAYOUT_PICTURES set to a folder it also saves a picture of the box.

// How it fits the project: the chapter editor's Language box lets a person type a language tag (BCP 47, such as pt-BR)
// and offers suggestions from the worker's list of tags. Three things can go wrong without any visible crash: the ranking
// of suggestions, the keyboard handling of the suggestion list, and the layout of the box with its "Choose..." button.
// This program checks all three without showing a window. It prints "FAIL: ..." lines and a final PASSED or FAILED;
// exit status 0 only when everything held.
// Import AppKit for the text field, text view and window classes.
import AppKit
// Import SwiftUI for Binding and NSHostingView.
import SwiftUI

// Unbuffered stdout, so the Python test sees every line even if the process dies.
setvbuf(stdout, nil, _IONBF, 0)

// Number of failed expectations; main-thread only.
@MainActor var failures = 0
/// Record one expectation: ok = the condition, what = the message shown when it is false.
@MainActor func expect(_ ok: Bool, _ what: String) {
    // On failure count it and print a FAIL line that the Python test detects.
    if !ok { failures += 1; print("FAIL: \(what)") }
}

// Short alias for the app's suggestion and ranking logic, to keep the long expect lines readable.
typealias C = LanguageTagComposer

/// Helper: the suggested tags (just the tag text) for what is typed, optionally with recently used tags that rank first in their group.
@MainActor func tags(_ lists: LanguageTagLists, _ typed: String, recent: [String] = []) -> [String] {
    // Ask the composer for suggestions and keep only each row's tag string (key path shorthand \.tag).
    C.suggestions(lists, typed, recent: recent).map(\.tag)
}

/// Mode "rank": checks the suggestion ranking as a pure function. Input: the decoded language lists from the worker. No window is created.
@MainActor func rank(_ lists: LanguageTagLists) {
    // The worker's reply must contain full tags at all; otherwise every later check would be meaningless.
    expect(!(lists.tags ?? []).isEmpty, "the worker's reply holds full tags")
    // Make a Set of every tag so membership can be tested quickly.
    let all = Set((lists.tags ?? []).map(\.tag))
    // Four well-known tags with region or script parts must exist (Brazilian Portuguese, Traditional Chinese, Serbian Latin, British English).
    expect(all.isSuperset(of: ["pt-BR", "zh-Hant", "sr-Latn-RS", "en-GB"]), "pt-BR, zh-Hant, sr-Latn-RS and en-GB are full tags")
    // An empty or blank box must suggest nothing.
    expect(tags(lists, "").isEmpty && tags(lists, "   ").isEmpty, "nothing is suggested for an empty box")
    // A three-letter code stored in a file (eng) must find the two-letter language (en) first.
    expect(tags(lists, "eng").first == "en", "a three-letter code a file stores suggests the language first: \(tags(lists, "eng").prefix(3))")
    // Typing the exact tag puts that tag first.
    expect(tags(lists, "en").first == "en", "the exact tag is first: \(tags(lists, "en").prefix(4))")
    // Searching by the English name puts English first and returns exactly 12 rows (the row cap).
    expect(tags(lists, "english").first == "en" && tags(lists, "english").count == 12, "searching by name puts English first: \(tags(lists, "english").prefix(5))")
    // A longer name that includes a region ("english (united k") must find en-GB first.
    expect(tags(lists, "english (united k").first == "en-GB", "a longer name finds the region: \(tags(lists, "english (united k").prefix(3))")
    // Everything typed as "pt-" ...
    let pt = tags(lists, "pt-")
    // ...must list the Portuguese variants and nothing else.
    expect(pt.contains("pt-BR") && pt.contains("pt-PT") && pt.allSatisfy { $0.hasPrefix("pt-") }, "pt- lists the Portuguese tags: \(pt)")
    // Matching is case-insensitive: lower-case pt-br finds pt-BR.
    expect(tags(lists, "pt-br").first == "pt-BR", "a tag is found whatever its case: \(tags(lists, "pt-br"))")
    // And upper-case PT-BR does too.
    expect(tags(lists, "PT-BR").first == "pt-BR", "capitals do not matter")
    // A name prefix (serb) must find Serbian near the top and include its Latin script variant.
    expect(tags(lists, "serb").prefix(4).contains("sr") && tags(lists, "serb").contains("sr-Latn-RS"), "a name start finds Serbian and its tags: \(tags(lists, "serb").prefix(6))")
    // Look up the script tag for Traditional Chinese.
    let zh = tags(lists, "zh-hant")
    // zh-hant must find the script tag first and include the Taiwan region form.
    expect(zh.first == "zh-Hant" && zh.contains("zh-Hant-TW"), "zh-hant finds the script tag first: \(zh.prefix(4))")
    // The code "und" (undetermined, the standard placeholder) must come first.
    expect(tags(lists, "und") == ["und"] || tags(lists, "und").first == "und", "und finds Undetermined first: \(tags(lists, "und").prefix(3))")
    // A private-use tag (x-...) is valid but has no list entry, so nothing is suggested (it must be kept as typed).
    expect(tags(lists, "x-private").isEmpty, "a custom tag simply shows nothing")
    // Gibberish matches nothing.
    expect(tags(lists, "zzzzzzzz").isEmpty, "no match shows nothing")
    // A one-letter search is capped at 12 rows, and an explicit limit of 5 is honoured.
    expect(tags(lists, "a").count == 12 && C.suggestions(lists, "a", limit: 5).count == 5, "at most 12 rows (or the limit)")
    // No tag may be listed twice in one result.
    expect(Set(tags(lists, "english")).count == tags(lists, "english").count, "no tag is listed twice")
    // "fren" finds French first, via the English name.
    expect(tags(lists, "fren").first == "fr", "a name start finds French first: \(tags(lists, "fren").prefix(3))")
    // "fran" finds French through its native name (francais).
    expect(tags(lists, "fran").contains("fr"), "the native name français is found from fran: \(tags(lists, "fran"))")
    // Typing the native name with its accent also finds French: accents do not block a match.
    expect(tags(lists, "français").first == "fr", "a native name finds French, accents ignored")
    // Recent tags come first within their group.
    // Take the plain ranked list for "en-"...
    let plain = tags(lists, "en-")
    // Take the last one; it would normally rank low, so promoting it proves the recent list works.
    let recentTag = plain.last!
    // Marking that tag as recent must make it first within its group.
    expect(tags(lists, "en-", recent: [recentTag]).first == recentTag, "a recent tag comes first within its group")
    // A recent region (en-NZ) must not push the exact language name (en) off the top for the search "english".
    expect(tags(lists, "english", recent: ["en-NZ"]).first == "en", "a recent region does not push the exact name down")
    // The tag's own three-letter code finds its language; the menus start on it.
    // canonicalLanguage turns a stored three-letter code (eng, FRE) into the registered two-letter language; a code that is already right (pt) is unchanged.
    expect(C.canonicalLanguage(lists, "eng") == "en" && C.canonicalLanguage(lists, "FRE") == "fr" && C.canonicalLanguage(lists, "pt") == "pt", "a stored three-letter code gives the registered language")
    // The picker: the best match for a language name shows its full tags.
    // The picker's search puts English first in either capitalisation, ahead of the English-based creole languages.
    expect(C.search(lists, "English").first?.subtag == "en" && C.search(lists, "english").first?.subtag == "en", "English comes before the English creoles in the picker")
    // Text that looks like a tag (pt-br) searches the language part (pt).
    expect(C.search(lists, "pt-br").first?.subtag == "pt", "text that looks like a tag searches its language")
    // All full tags listed under Portuguese.
    let under = C.tags(lists, under: "pt").map(\.tag)
    // They must include Brazil and Portugal.
    expect(under.contains("pt-BR") && under.contains("pt-PT"), "the picker lists Portuguese's full tags")
    // Typing "pt-b" must narrow the list to exactly pt-BR.
    expect(C.tags(lists, under: "pt", matching: "pt-b").map(\.tag) == ["pt-BR"], "typing narrows the listed tags: \(C.tags(lists, under: "pt", matching: "pt-b").map(\.tag))")
    // Serbian's tags must include the Latin-script Serbia form.
    expect(C.tags(lists, under: "sr").map(\.tag).contains("sr-Latn-RS"), "Serbian's full tags include sr-Latn-RS")
}

/// A small mutable holder standing in for the app's data: the text in the box and the tags the person has picked, so closures can change them.
final class Box { var text = ""; var picked: [String] = [] }

/// Mode "model": checks the suggestion list's key handling and the text box's delegate (the object receiving typing and key events) with no window.
@MainActor func model(_ lists: LanguageTagLists) {
    // A fresh suggestion list (empty, not shown).
    let list = SuggestionList()
    // An empty list must not claim any key: move returns false, no choice, nothing to dismiss, so keys pass to the text box.
    expect(!list.visible && !list.move(1) && list.choice() == nil && !list.dismiss(), "an empty list uses no keys")
    // Fill it with the "pt-" suggestions.
    list.update(C.suggestions(lists, "pt-"))
    // After typing nothing is chosen (selected -1), so Return keeps exactly what was typed.
    expect(list.visible && list.selected == -1 && list.choice() == nil, "after typing nothing is chosen, so Return keeps what was typed")
    // Down chooses the first row, and choice() returns that row.
    expect(list.move(1) && list.selected == 0 && list.choice()?.tag == list.rows[0].tag, "Down chooses the first row")
    // Up from the first row wraps around to the last row.
    expect(list.move(-1) && list.selected == list.rows.count - 1, "Up from the first row wraps to the last")
    // Down from the last row wraps to the first row.
    expect(list.move(1) && list.selected == 0, "Down from the last row wraps to the first")
    // Escape closes the list once; a second Escape is not used (returns false) so the window can handle it.
    expect(list.dismiss() && !list.visible && list.choice() == nil && !list.dismiss(), "Escape closes the list once, then is not used")
    // Typing again with a new text ...
    list.update(C.suggestions(lists, "pt-br"))
    // ...shows the list again.
    expect(list.visible, "typing again shows the list again")

    // The box's delegate, with no window: keys while the list shows.
    // The holder for the fake app data.
    let box = Box()
    // A SwiftUI Binding wired to the holder's text, as the real view would pass in.
    let binding = Binding(get: { box.text }, set: { box.text = $0 })
    // Build the real suggestion field with the binding, a suggestion source and a callback that records picked tags.
    let field = LanguageSuggestionField(text: binding, suggest: { C.suggestions(lists, $0) }, picked: { box.picked.append($0) })
    // The Coordinator is the AppKit delegate that SwiftUI creates for the field; tests drive it directly.
    let coordinator = LanguageSuggestionField.Coordinator(field)
    // A real text field, never shown.
    let text = NSTextField(string: "")
    // Tell the coordinator which field it is managing.
    coordinator.field = text
    // A text view stands in for the field editor (the shared editor AppKit uses while typing) as the delegate method requires one.
    let view = NSTextView()
    /// Local helper: send a keyboard command selector (like moveDown) to the delegate; the return value says whether it handled the key.
    func key(_ selector: Selector) -> Bool { coordinator.control(text, textView: view, doCommandBy: selector) }
    // Simulate the person typing "pt-".
    text.stringValue = "pt-"
    // Post the notification AppKit would send after each edit so the coordinator updates its list.
    coordinator.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: text))
    // Typing must update the bound text and show the suggestion list.
    expect(box.text == "pt-" && coordinator.list.visible, "typing updates the text and lists suggestions")
    // Return with nothing chosen must return false (not handled), leaving the typed text alone.
    expect(key(#selector(NSResponder.insertNewline(_:))) == false, "Return with nothing chosen is left to the box, so the typed text stays")
    // ...and no tag must be recorded as picked.
    expect(box.text == "pt-" && box.picked.isEmpty, "…and nothing is picked")
    // Refresh the list again after the earlier checks.
    coordinator.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: text))
    // Down twice must both be handled while the list shows.
    expect(key(#selector(NSResponder.moveDown(_:))) && key(#selector(NSResponder.moveDown(_:))), "Down is used while the list shows")
    // The second row is the one now selected, so remember its tag.
    let second = coordinator.list.rows[1].tag
    // Return must take the selected row (handled = true).
    expect(key(#selector(NSResponder.insertNewline(_:))), "Return takes the chosen row")
    // The chosen tag is now in the bound text and the field, recorded as picked, and the list is closed.
    expect(box.text == second && text.stringValue == second && box.picked == [second] && !coordinator.list.visible, "the chosen tag is in the box and remembered: \(box.text)")
    // With the list closed, Down and Escape must be left to the system (return false).
    expect(key(#selector(NSResponder.moveDown(_:))) == false && key(#selector(NSResponder.cancelOperation(_:))) == false, "with the list closed Up, Down and Escape are left alone")
    // Type "port" (no exact tag, but suggestions exist).
    text.stringValue = "port"
    // Update the list.
    coordinator.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: text))
    // Escape must close the list and keep the typed "port".
    expect(key(#selector(NSResponder.cancelOperation(_:))) && !coordinator.list.visible && box.text == "port", "Escape closes the list and keeps the typed text")
    // Type a private-use tag.
    text.stringValue = "x-private"
    // Update the list.
    coordinator.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: text))
    // No list, text unchanged and Return not claimed: custom tags are kept as typed.
    expect(!coordinator.list.visible && box.text == "x-private" && key(#selector(NSResponder.insertNewline(_:))) == false, "a custom tag is kept as typed")
}

/// What a SwiftUI button looks like from outside: AppKit buttons, and accessibility elements with the button role.
/// A snapshot of one button found in the view tree: its title, where it is, whether it is enabled and its help text.
struct Seen { var title: String; var frame: CGRect; var enabled: Bool; var help: String? }

/// Search a hosted view for buttons, both AppKit NSButtons and SwiftUI buttons seen through accessibility. Input: the view. Output: the buttons found. Reason: SwiftUI buttons may or may not be NSButtons, depending on the macOS version.
@MainActor func buttons(in view: NSView) -> [Seen] {
    // The result list, filled as the tree is walked.
    var found: [Seen] = []
    /// Recursive local function; depth guards against loops in the accessibility tree.
    func walk(_ element: Any, _ depth: Int) {
        // Stop after 12 levels deep.
        if depth > 12 { return }
        // A real AppKit button: record its title, frame converted to the host's coordinates, enabled state and tooltip.
        if let button = element as? NSButton {
            found.append(Seen(title: button.title, frame: button.convert(button.bounds, to: view), enabled: button.isEnabled, help: button.toolTip))
        // Otherwise anything whose accessibility role is button (a SwiftUI button) counts.
        } else if let object = element as? NSAccessibilityProtocol, object.accessibilityRole() == .button {
            // Convert the accessibility frame from screen to window to view coordinates; .zero when the view has no window.
            let frame = view.window.map { $0.convertFromScreen(object.accessibilityFrame()) }.map { view.convert($0, from: nil) } ?? .zero
            // Record the button using the label if there is no title.
            found.append(Seen(title: object.accessibilityTitle() ?? object.accessibilityLabel() ?? "", frame: frame,
                              // Enabled flag and help text come from accessibility.
                              enabled: object.isAccessibilityEnabled(), help: object.accessibilityHelp()))
        }
        // Walk into AppKit subviews.
        if let nsview = element as? NSView { for sub in nsview.subviews { walk(sub, depth + 1) } }
        // Walk into accessibility children as well (SwiftUI exposes controls there).
        for child in (element as? NSAccessibilityProtocol)?.accessibilityChildren() ?? [] { walk(child, depth + 1) }
    }
    // Start the walk at the root.
    walk(view, 0)
    // Return everything found.
    return found
}

/// Collect every NSTextField inside a view (the Language box is one of them).
@MainActor func fields(in view: NSView) -> [NSTextField] {
    // Result list.
    var found: [NSTextField] = []
    // If this view is a text field, keep it.
    if let field = view as? NSTextField { found.append(field) }
    // Recurse into subviews and add what they find.
    for sub in view.subviews { found += fields(in: sub) }
    // Hand back the fields.
    return found
}

/// Debug helper: print an indented outline of views and accessibility elements; used only when MEEDYA_DUMP is set, to help work out why a check failed.
@MainActor func outline(_ element: Any, _ depth: Int = 0) {
    // Limit the depth to 8.
    if depth > 8 { return }
    // The accessibility role name, or "-" when there is none.
    let role = (element as? NSAccessibilityProtocol)?.accessibilityRole()?.rawValue ?? "-"
    // The accessibility label, or empty.
    let label = (element as? NSAccessibilityProtocol)?.accessibilityLabel() ?? ""
    // Print the element's type, role and label, indented by depth.
    print(String(repeating: "  ", count: depth) + "\(type(of: element)) role=\(role) label=\(label)")
    // Recurse into subviews.
    if let view = element as? NSView { for sub in view.subviews { outline(sub, depth + 1) } }
    // Recurse into accessibility children.
    for child in (element as? NSAccessibilityProtocol)?.accessibilityChildren() ?? [] { outline(child, depth + 1) }
}

/// Mode "layout": hosts the real Language box in a never-shown window at two widths and checks the text box, the room for the Choose button and that everything fits.
@MainActor func layout() {
    // Two window widths: a narrow 520 and a wide 900.
    for size in [CGSize(width: 520, height: 80), CGSize(width: 900, height: 80)] {
        // The box's stored language, a variable so the binding can write to it.
        var language = "pt-BR"
        // Host the real LanguageTagField with a binding to that variable.
        let host = NSHostingView(rootView: LanguageTagField(language: Binding(get: { language }, set: { language = $0 })))
        // A never-shown window of the chosen size.
        let window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled], backing: .buffered, defer: true)
        // ARC owns the window, so AppKit must not release it on close.
        window.isReleasedWhenClosed = false
        // Put the host view in the window.
        window.contentView = host
        // Six rounds of layout and short waits so SwiftUI settles.
        for _ in 0..<6 { host.layoutSubtreeIfNeeded(); RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
        // Text added to every message so a failure says which width it happened at.
        let name = "at \(Int(size.width)) wide"
        // Find the one editable text field: that is the typing box.
        let box = fields(in: host).first { $0.isEditable }
        // The box must exist.
        expect(box != nil, "the Language text box is there \(name)")
        // It must show the stored tag.
        expect(box?.stringValue == "pt-BR", "the box shows the stored tag \(name)")
        // It must be named "Language tag" for VoiceOver (screen reader) users.
        expect(box?.accessibilityLabel() == "Language tag", "the box is labelled for VoiceOver \(name)")
        // It must be at least 100 points wide so a long tag such as sr-Latn-RS is not cut off.
        expect((box?.frame.width ?? 0) >= 100, "the box is wide enough for a full tag such as sr-Latn-RS \(name): \(box?.frame.width ?? 0)")
        // With MEEDYA_DUMP set in the environment, print the outline for debugging.
        if ProcessInfo.processInfo.environment["MEEDYA_DUMP"] != nil { outline(host) }
        // A window that is never shown does not build SwiftUI's accessibility tree, so the button cannot be found by
        // name here. What can be measured is the room the row asks for: the box is 110 wide, and a bare round icon
        // would add about 20, where a button labelled Choose… adds 60 or more.
        // Extra width the row asks for beyond the box itself.
        let extra = host.fittingSize.width - (box?.frame.width ?? 0)
        // There must be at least 60 points extra: room for a button labelled Choose..., not just a 20 point round icon.
        expect(extra >= 60, "the row has room for a labelled Choose… button beside the box \(name): \(extra) wide")
        // The whole row must stay one line high (40 points or less).
        expect(host.fittingSize.height <= 40, "the row stays one line high \(name): \(host.fittingSize.height)")
        // No button may be the old bare icon (its title would contain "chevron").
        expect(!buttons(in: host).contains { $0.title.contains("chevron") }, "the bare round icon is gone \(name)")
        // If MEEDYA_LAYOUT_PICTURES names a folder (and a bitmap can be made), save a picture of the box there for humans to look at.
        if let path = ProcessInfo.processInfo.environment["MEEDYA_LAYOUT_PICTURES"], let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) {
            // Draw the host view into the bitmap.
            host.cacheDisplay(in: host.bounds, to: picture)
            // Write the bitmap as a PNG; try? ignores a write failure because the picture is optional.
            try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path + "/language-box-\(Int(size.width)).png"))
        }
        // The row's natural width must not exceed the window width.
        expect(host.fittingSize.width <= size.width, "the whole Language box fits \(name): \(host.fittingSize)")
    }
    // Second scenario: a disabled box.
    var language = "en"
    // Host the field with disabled: true.
    let host = NSHostingView(rootView: LanguageTagField(language: Binding(get: { language }, set: { language = $0 }), disabled: true))
    // A never-shown window.
    let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 520, height: 80), styleMask: [.titled], backing: .buffered, defer: true)
    // ARC owns it.
    window.isReleasedWhenClosed = false
    // Put the host in the window.
    window.contentView = host
    // Four rounds of layout.
    for _ in 0..<4 { host.layoutSubtreeIfNeeded(); RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
    // Either the editable field is disabled or no field is both enabled and editable: the box cannot be edited.
    expect(fields(in: host).first { $0.isEditable }?.isEnabled == false || fields(in: host).allSatisfy { !$0.isEnabled || !$0.isEditable }, "a disabled Language box cannot be edited")
}

/// Reads the command line and runs the chosen mode.
@MainActor func run() {
    // .prohibited keeps the program invisible (no Dock icon, no windows).
    NSApplication.shared.setActivationPolicy(.prohibited)
    // The command-line words: [1] is the mode, [2] the lists file.
    let arguments = CommandLine.arguments
    // Need at least two arguments and a readable file; otherwise stop.
    guard arguments.count > 2, let data = FileManager.default.contents(atPath: arguments[2]),
          // Decode the JSON file as the worker's language lists; try? gives nil on bad JSON so the guard fails.
          let lists = try? JSONDecoder().decode(LanguageTagLists.self, from: data) else {
        // Report the problem as a FAIL line and exit 1.
        print("FAIL: the language lists could not be read"); exit(1)
    }
    // Choose the check by mode name.
    switch arguments[1] {
    // Run the ranking check.
    case "rank": rank(lists)
    // Run the key-handling check.
    case "model": model(lists)
    // Run the layout check.
    case "layout": layout()
    // Unknown mode: report it and count a failure.
    default: print("FAIL: unknown mode"); failures += 1
    }
    // Print the verdict line.
    print(failures == 0 ? "PASSED" : "FAILED")
    // Exit 0 on success, 1 on failure.
    exit(failures == 0 ? 0 : 1)
}

// Start run() on the main actor; assumeIsolated asserts we are already on the main thread.
MainActor.assumeIsolated { run() }
