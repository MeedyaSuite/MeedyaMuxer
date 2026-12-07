// Checks the Language box's suggestions and its labelled button, with no window shown (#367, D-220).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_language_field.py with the chapter editor's Swift files as main.swift. Nothing is ordered front,
// nothing is typed by a person and no preference file is written. Argument 1 is a file holding the worker's
// `--language-tags` reply. Modes:
//   rank LISTS    the rows suggested for what is typed (pure function, no window)
//   model LISTS   the list's keys (Down, Up, Return, Escape) and the box's delegate, with no window
//   layout LISTS  the real Language box hosted in a window that is never shown: its text box and the room for its
//                 "Choose…" button. With MEEDYA_LAYOUT_PICTURES set to a folder it also saves a picture of the box.

import AppKit
import SwiftUI

setvbuf(stdout, nil, _IONBF, 0)

@MainActor var failures = 0
@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}

typealias C = LanguageTagComposer

@MainActor func tags(_ lists: LanguageTagLists, _ typed: String, recent: [String] = []) -> [String] {
    C.suggestions(lists, typed, recent: recent).map(\.tag)
}

@MainActor func rank(_ lists: LanguageTagLists) {
    expect(!(lists.tags ?? []).isEmpty, "the worker's reply holds full tags")
    let all = Set((lists.tags ?? []).map(\.tag))
    expect(all.isSuperset(of: ["pt-BR", "zh-Hant", "sr-Latn-RS", "en-GB"]), "pt-BR, zh-Hant, sr-Latn-RS and en-GB are full tags")
    expect(tags(lists, "").isEmpty && tags(lists, "   ").isEmpty, "nothing is suggested for an empty box")
    expect(tags(lists, "eng").first == "en", "a three-letter code a file stores suggests the language first: \(tags(lists, "eng").prefix(3))")
    expect(tags(lists, "en").first == "en", "the exact tag is first: \(tags(lists, "en").prefix(4))")
    expect(tags(lists, "english").first == "en" && tags(lists, "english").count == 12, "searching by name puts English first: \(tags(lists, "english").prefix(5))")
    expect(tags(lists, "english (united k").first == "en-GB", "a longer name finds the region: \(tags(lists, "english (united k").prefix(3))")
    let pt = tags(lists, "pt-")
    expect(pt.contains("pt-BR") && pt.contains("pt-PT") && pt.allSatisfy { $0.hasPrefix("pt-") }, "pt- lists the Portuguese tags: \(pt)")
    expect(tags(lists, "pt-br").first == "pt-BR", "a tag is found whatever its case: \(tags(lists, "pt-br"))")
    expect(tags(lists, "PT-BR").first == "pt-BR", "capitals do not matter")
    expect(tags(lists, "serb").prefix(4).contains("sr") && tags(lists, "serb").contains("sr-Latn-RS"), "a name start finds Serbian and its tags: \(tags(lists, "serb").prefix(6))")
    let zh = tags(lists, "zh-hant")
    expect(zh.first == "zh-Hant" && zh.contains("zh-Hant-TW"), "zh-hant finds the script tag first: \(zh.prefix(4))")
    expect(tags(lists, "und") == ["und"] || tags(lists, "und").first == "und", "und finds Undetermined first: \(tags(lists, "und").prefix(3))")
    expect(tags(lists, "x-private").isEmpty, "a custom tag simply shows nothing")
    expect(tags(lists, "zzzzzzzz").isEmpty, "no match shows nothing")
    expect(tags(lists, "a").count == 12 && C.suggestions(lists, "a", limit: 5).count == 5, "at most 12 rows (or the limit)")
    expect(Set(tags(lists, "english")).count == tags(lists, "english").count, "no tag is listed twice")
    expect(tags(lists, "fren").first == "fr", "a name start finds French first: \(tags(lists, "fren").prefix(3))")
    expect(tags(lists, "fran").contains("fr"), "the native name français is found from fran: \(tags(lists, "fran"))")
    expect(tags(lists, "français").first == "fr", "a native name finds French, accents ignored")
    // Recent tags come first within their group.
    let plain = tags(lists, "en-")
    let recentTag = plain.last!
    expect(tags(lists, "en-", recent: [recentTag]).first == recentTag, "a recent tag comes first within its group")
    expect(tags(lists, "english", recent: ["en-NZ"]).first == "en", "a recent region does not push the exact name down")
    // The tag's own three-letter code finds its language; the menus start on it.
    expect(C.canonicalLanguage(lists, "eng") == "en" && C.canonicalLanguage(lists, "FRE") == "fr" && C.canonicalLanguage(lists, "pt") == "pt", "a stored three-letter code gives the registered language")
    // The picker: the best match for a language name shows its full tags.
    expect(C.search(lists, "English").first?.subtag == "en" && C.search(lists, "english").first?.subtag == "en", "English comes before the English creoles in the picker")
    expect(C.search(lists, "pt-br").first?.subtag == "pt", "text that looks like a tag searches its language")
    let under = C.tags(lists, under: "pt").map(\.tag)
    expect(under.contains("pt-BR") && under.contains("pt-PT"), "the picker lists Portuguese's full tags")
    expect(C.tags(lists, under: "pt", matching: "pt-b").map(\.tag) == ["pt-BR"], "typing narrows the listed tags: \(C.tags(lists, under: "pt", matching: "pt-b").map(\.tag))")
    expect(C.tags(lists, under: "sr").map(\.tag).contains("sr-Latn-RS"), "Serbian's full tags include sr-Latn-RS")
}

final class Box { var text = ""; var picked: [String] = [] }

@MainActor func model(_ lists: LanguageTagLists) {
    let list = SuggestionList()
    expect(!list.visible && !list.move(1) && list.choice() == nil && !list.dismiss(), "an empty list uses no keys")
    list.update(C.suggestions(lists, "pt-"))
    expect(list.visible && list.selected == -1 && list.choice() == nil, "after typing nothing is chosen, so Return keeps what was typed")
    expect(list.move(1) && list.selected == 0 && list.choice()?.tag == list.rows[0].tag, "Down chooses the first row")
    expect(list.move(-1) && list.selected == list.rows.count - 1, "Up from the first row wraps to the last")
    expect(list.move(1) && list.selected == 0, "Down from the last row wraps to the first")
    expect(list.dismiss() && !list.visible && list.choice() == nil && !list.dismiss(), "Escape closes the list once, then is not used")
    list.update(C.suggestions(lists, "pt-br"))
    expect(list.visible, "typing again shows the list again")

    // The box's delegate, with no window: keys while the list shows.
    let box = Box()
    let binding = Binding(get: { box.text }, set: { box.text = $0 })
    let field = LanguageSuggestionField(text: binding, suggest: { C.suggestions(lists, $0) }, picked: { box.picked.append($0) })
    let coordinator = LanguageSuggestionField.Coordinator(field)
    let text = NSTextField(string: "")
    coordinator.field = text
    let view = NSTextView()
    func key(_ selector: Selector) -> Bool { coordinator.control(text, textView: view, doCommandBy: selector) }
    text.stringValue = "pt-"
    coordinator.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: text))
    expect(box.text == "pt-" && coordinator.list.visible, "typing updates the text and lists suggestions")
    expect(key(#selector(NSResponder.insertNewline(_:))) == false, "Return with nothing chosen is left to the box, so the typed text stays")
    expect(box.text == "pt-" && box.picked.isEmpty, "…and nothing is picked")
    coordinator.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: text))
    expect(key(#selector(NSResponder.moveDown(_:))) && key(#selector(NSResponder.moveDown(_:))), "Down is used while the list shows")
    let second = coordinator.list.rows[1].tag
    expect(key(#selector(NSResponder.insertNewline(_:))), "Return takes the chosen row")
    expect(box.text == second && text.stringValue == second && box.picked == [second] && !coordinator.list.visible, "the chosen tag is in the box and remembered: \(box.text)")
    expect(key(#selector(NSResponder.moveDown(_:))) == false && key(#selector(NSResponder.cancelOperation(_:))) == false, "with the list closed Up, Down and Escape are left alone")
    text.stringValue = "port"
    coordinator.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: text))
    expect(key(#selector(NSResponder.cancelOperation(_:))) && !coordinator.list.visible && box.text == "port", "Escape closes the list and keeps the typed text")
    text.stringValue = "x-private"
    coordinator.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: text))
    expect(!coordinator.list.visible && box.text == "x-private" && key(#selector(NSResponder.insertNewline(_:))) == false, "a custom tag is kept as typed")
}

/// What a SwiftUI button looks like from outside: AppKit buttons, and accessibility elements with the button role.
struct Seen { var title: String; var frame: CGRect; var enabled: Bool; var help: String? }

@MainActor func buttons(in view: NSView) -> [Seen] {
    var found: [Seen] = []
    func walk(_ element: Any, _ depth: Int) {
        if depth > 12 { return }
        if let button = element as? NSButton {
            found.append(Seen(title: button.title, frame: button.convert(button.bounds, to: view), enabled: button.isEnabled, help: button.toolTip))
        } else if let object = element as? NSAccessibilityProtocol, object.accessibilityRole() == .button {
            let frame = view.window.map { $0.convertFromScreen(object.accessibilityFrame()) }.map { view.convert($0, from: nil) } ?? .zero
            found.append(Seen(title: object.accessibilityTitle() ?? object.accessibilityLabel() ?? "", frame: frame,
                              enabled: object.isAccessibilityEnabled(), help: object.accessibilityHelp()))
        }
        if let nsview = element as? NSView { for sub in nsview.subviews { walk(sub, depth + 1) } }
        for child in (element as? NSAccessibilityProtocol)?.accessibilityChildren() ?? [] { walk(child, depth + 1) }
    }
    walk(view, 0)
    return found
}

@MainActor func fields(in view: NSView) -> [NSTextField] {
    var found: [NSTextField] = []
    if let field = view as? NSTextField { found.append(field) }
    for sub in view.subviews { found += fields(in: sub) }
    return found
}

@MainActor func outline(_ element: Any, _ depth: Int = 0) {
    if depth > 8 { return }
    let role = (element as? NSAccessibilityProtocol)?.accessibilityRole()?.rawValue ?? "-"
    let label = (element as? NSAccessibilityProtocol)?.accessibilityLabel() ?? ""
    print(String(repeating: "  ", count: depth) + "\(type(of: element)) role=\(role) label=\(label)")
    if let view = element as? NSView { for sub in view.subviews { outline(sub, depth + 1) } }
    for child in (element as? NSAccessibilityProtocol)?.accessibilityChildren() ?? [] { outline(child, depth + 1) }
}

@MainActor func layout() {
    for size in [CGSize(width: 520, height: 80), CGSize(width: 900, height: 80)] {
        var language = "pt-BR"
        let host = NSHostingView(rootView: LanguageTagField(language: Binding(get: { language }, set: { language = $0 })))
        let window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled], backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        window.contentView = host
        for _ in 0..<6 { host.layoutSubtreeIfNeeded(); RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
        let name = "at \(Int(size.width)) wide"
        let box = fields(in: host).first { $0.isEditable }
        expect(box != nil, "the Language text box is there \(name)")
        expect(box?.stringValue == "pt-BR", "the box shows the stored tag \(name)")
        expect(box?.accessibilityLabel() == "Language tag", "the box is labelled for VoiceOver \(name)")
        expect((box?.frame.width ?? 0) >= 100, "the box is wide enough for a full tag such as sr-Latn-RS \(name): \(box?.frame.width ?? 0)")
        if ProcessInfo.processInfo.environment["MEEDYA_DUMP"] != nil { outline(host) }
        // A window that is never shown does not build SwiftUI's accessibility tree, so the button cannot be found by
        // name here. What can be measured is the room the row asks for: the box is 110 wide, and a bare round icon
        // would add about 20, where a button labelled Choose… adds 60 or more.
        let extra = host.fittingSize.width - (box?.frame.width ?? 0)
        expect(extra >= 60, "the row has room for a labelled Choose… button beside the box \(name): \(extra) wide")
        expect(host.fittingSize.height <= 40, "the row stays one line high \(name): \(host.fittingSize.height)")
        expect(!buttons(in: host).contains { $0.title.contains("chevron") }, "the bare round icon is gone \(name)")
        if let path = ProcessInfo.processInfo.environment["MEEDYA_LAYOUT_PICTURES"], let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) {
            host.cacheDisplay(in: host.bounds, to: picture)
            try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path + "/language-box-\(Int(size.width)).png"))
        }
        expect(host.fittingSize.width <= size.width, "the whole Language box fits \(name): \(host.fittingSize)")
    }
    var language = "en"
    let host = NSHostingView(rootView: LanguageTagField(language: Binding(get: { language }, set: { language = $0 }), disabled: true))
    let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 520, height: 80), styleMask: [.titled], backing: .buffered, defer: true)
    window.isReleasedWhenClosed = false
    window.contentView = host
    for _ in 0..<4 { host.layoutSubtreeIfNeeded(); RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
    expect(fields(in: host).first { $0.isEditable }?.isEnabled == false || fields(in: host).allSatisfy { !$0.isEnabled || !$0.isEditable }, "a disabled Language box cannot be edited")
}

@MainActor func run() {
    NSApplication.shared.setActivationPolicy(.prohibited)
    let arguments = CommandLine.arguments
    guard arguments.count > 2, let data = FileManager.default.contents(atPath: arguments[2]),
          let lists = try? JSONDecoder().decode(LanguageTagLists.self, from: data) else {
        print("FAIL: the language lists could not be read"); exit(1)
    }
    switch arguments[1] {
    case "rank": rank(lists)
    case "model": model(lists)
    case "layout": layout()
    default: print("FAIL: unknown mode"); failures += 1
    }
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}

MainActor.assumeIsolated { run() }
