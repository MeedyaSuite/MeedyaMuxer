// The one rule for which value an option has: this file's own choice, then Batch Defaults, then Settings, then the built-in value (D-518).
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: pure Foundation code with no app types, so tests/option_resolver_check.swift compiles it on its own. The app
// instantiates it with QueueOptions (see QueueOptions.fields) and Workflow.effectiveOptions(for:) is the only place that asks.
// Foundation: Set and Dictionary only (https://developer.apple.com/documentation/foundation).
import Foundation

/// One option as the resolver sees it: a name, how to tell whether two option sets differ in it, and how to copy it across.
/// Built from a key path, so the field table in the app is one line per option.
struct OptionField<Options> {
    /// The option's name, used to record that a file changed it.
    let name: String
    /// True when the two option sets hold different values for this option.
    let differs: (Options, Options) -> Bool
    /// Copies this option's value from the first set into the second.
    let copy: (Options, inout Options) -> Void

    /// Makes a field from a writable key path to an Equatable value.
    init<Value: Equatable>(_ name: String, _ path: WritableKeyPath<Options, Value>) {
        // Keep the name.
        self.name = name
        // Different when the two values are not equal.
        self.differs = { $0[keyPath: path] != $1[keyPath: path] }
        // Copy the value across by key path.
        self.copy = { from, into in into[keyPath: path] = from[keyPath: path] }
    }
}

/// What a file keeps when its options are changed: ONLY the options the person changed, with their values (D-518).
/// Every other option follows Batch Defaults, so a later change to the defaults still reaches this file.
struct OptionOverride<Options> {
    /// The names of the options the person changed for this file.
    var changed: Set<String> = []
    /// A set of options whose values are read only for the names in `changed`; the rest of it is never looked at.
    var values: Options

    /// True when nothing was changed, which means the file follows Batch Defaults and needs no record.
    var isEmpty: Bool { changed.isEmpty }
}

/// The pure rules.
enum OptionResolver {
    /// One value with its four possible sources: the file's own choice, then Batch Defaults, then Settings, then the built-in
    /// value. The first one that is not nil wins (D-518). `limit` is for a permission in Settings that a file cannot override
    /// (D-548): when it is false the answer is `whenLimited` whatever the other layers say.
    static func layered<Value>(file: Value?, batch: Value?, setting: Value?, builtIn: Value,
                               limit: Bool = true, whenLimited: Value? = nil) -> Value {
        // A limit that is switched off wins over every layer.
        if !limit, let fixed = whenLimited { return fixed }
        // The first layer that has a value, in the order of D-518.
        return file ?? batch ?? setting ?? builtIn
    }

    /// The options a file really has: Batch Defaults, then an automatic change (a format chosen only to make the file
    /// usable), then the options the person changed for this file. The person's own choice always beats the automatic one.
    static func resolve<Options>(batch: Options, override: OptionOverride<Options>?, automatic: ((inout Options) -> Void)? = nil,
                                 fields: [OptionField<Options>]) -> Options {
        // Start from Batch Defaults (a value copy).
        var result = batch
        // An automatic change comes first, so a field the person changed can still beat it.
        automatic?(&result)
        // Without a record of the person's changes there is nothing more to apply.
        guard let override else { return result }
        // Copy over only the fields the person changed.
        for field in fields where override.changed.contains(field.name) { field.copy(override.values, &result) }
        // The file's options.
        return result
    }

    /// The record after the person saved the Edit Options sheet: the options changed earlier, plus every option that now
    /// differs from what the sheet started with. Nil when nothing is changed at all (the file then follows Batch Defaults).
    static func recorded<Options>(earlier: OptionOverride<Options>?, before: Options, after: Options,
                                  fields: [OptionField<Options>]) -> OptionOverride<Options>? {
        // Start from what was recorded before, or an empty record holding the new values.
        var record = earlier ?? OptionOverride(changed: [], values: after)
        // The new values replace the old ones for every option that was already changed.
        for field in fields where record.changed.contains(field.name) { field.copy(after, &record.values) }
        // An option that differs from what the sheet started with was changed in the sheet.
        for field in fields where field.differs(before, after) {
            // Remember the name and the value.
            record.changed.insert(field.name)
            field.copy(after, &record.values)
        }
        // Nothing changed means no record.
        return record.isEmpty ? nil : record
    }

    /// A record from a full set of options, for a restored job: every option that differs from Batch Defaults is a change.
    static func recorded<Options>(full: Options, against batch: Options, fields: [OptionField<Options>]) -> OptionOverride<Options>? {
        // The same rule as a saved sheet, with the batch as the starting point.
        recorded(earlier: nil, before: batch, after: full, fields: fields)
    }

    /// The names of the options a record changes, in the field table's order (for the "Custom" tooltip and the copy sheet).
    static func changedNames<Options>(_ record: OptionOverride<Options>, fields: [OptionField<Options>]) -> [String] {
        // Field order keeps the list steady from one look to the next (a Set has no order).
        fields.map(\.name).filter { record.changed.contains($0) }
    }

    /// What copying one file's own changes onto another file gives (D-532). Only options the person changed are carried; an option
    /// that `skip` says cannot be copied sensibly is left out and named in `leftOut`. The other file's own earlier changes stay,
    /// except where the copied ones replace them.
    /// - Parameters:
    ///   - source: the changes of the file being copied from.
    ///   - earlier: the record the other file already has, or nil.
    ///   - fields: the field table.
    ///   - skip: asked with an option's name and the source's values; true means "do not copy this".
    /// - Returns: the other file's new record (nil when it still has no changes) and the names that were left out.
    static func carried<Options>(from source: OptionOverride<Options>, onto earlier: OptionOverride<Options>?,
                                 fields: [OptionField<Options>], skip: (String, Options) -> Bool)
        -> (record: OptionOverride<Options>?, leftOut: [String]) {
        // Start from the other file's record, or an empty one that borrows the source's values.
        var record = earlier ?? OptionOverride(changed: [], values: source.values)
        var leftOut: [String] = []
        // Walk the field table so the order is always the same.
        for field in fields where source.changed.contains(field.name) {
            // A choice tied to one file's own tracks is not copied.
            if skip(field.name, source.values) { leftOut.append(field.name); continue }
            // Carry the name and the value.
            record.changed.insert(field.name)
            field.copy(source.values, &record.values)
        }
        // No record at all when nothing is changed.
        return (record.isEmpty ? nil : record, leftOut)
    }
}
