// The scene view of the "Save from a Disc" sheet: the scenes on the disc on the left, the person's own path on the right (D-469, D-475, D-476, D-483).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// What this file is for: some discs hold several versions, angles or scenes that the disc's own programs choose between. A file can hold only
// one path, so the person builds that path here: scenes can be added, used again, dragged or moved by menu, set to another angle, and left out.
// The sheet shows the sheet's own rules and the helper's check as words in red, and asks once about joins the disc never plays one after the other.
//
// How it fits: this view is shown inside DiscSheet (same window, no sheet on a sheet). The state is DiscSheetModel; the pictures come from the
// helper as they are made. Nothing is saved from here: Add to Queue adds one ordinary job. No disc program is run or interpreted (D-475).

// SwiftUI draws the view.
import SwiftUI

/// The scene view. It needs the sheet's model, which holds the path, the pictures and the folder.
struct DiscScenePicker: View {
    // The sheet's state.
    @ObservedObject var model: DiscSheetModel

    // MARK: Left: the scenes on the disc

    /// One scene of the disc, in a section.
    /// - Parameter entry: where the scene plays in the section.
    private func discRow(_ entry: DiscSceneEntry) -> some View {
        let scene = model.scene(entry.scene)
        let name = model.sceneName(entry.scene)
        let also = model.alsoIn(entry.scene)
        return HStack(spacing: 8) {
            DiscPicture(url: model.pictures["\(entry.scene)|1"], error: model.pictureErrors["\(entry.scene)|1"], width: 96, height: 54)
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 6) {
                    Text(name).bold()
                    Text(DiscRules.clock(scene?.seconds ?? 0))
                    if let scene, !scene.chapterStarts.isEmpty { Text("Chapter").foregroundStyle(.secondary) }
                }
                Group {
                    if entry.seamlessToNext { Text("Joins seamlessly to the next") }
                    if let scene, scene.angles > 1 { Text("\(scene.angles) angles") }
                    if !also.isEmpty { Text("Also in Version \(also.map(String.init).joined(separator: ", "))") }
                }
                .font(.caption).foregroundStyle(.secondary)
                if scene?.missing ?? false { Text("Missing or unreadable").font(.caption).foregroundStyle(.red) }
            }
            Spacer()
            Button("Add") { model.addScene(entry.scene) }
                .accessibilityLabel("Add \(name.lowercased()) to your path")
        }
        .padding(.vertical, 3)
        .accessibilityElement(children: .contain)
    }

    /// The left column.
    private var discColumn: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Scenes on the disc").font(.headline)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    ForEach(model.currentGroup?.sections ?? []) { section in
                        HStack {
                            Text(section.label).font(.subheadline.bold())
                            if section.mayChoose {
                                Text("May choose scenes").font(.caption.bold()).padding(.horizontal, 6).padding(.vertical, 2)
                                    .background(Capsule().fill(Color.accentColor.opacity(0.2)))
                            }
                        }
                        .padding(.top, 8)
                        ForEach(Array(section.entries.enumerated()), id: \.offset) { _, entry in
                            discRow(entry)
                            Divider()
                        }
                    }
                }
                .padding(.trailing, 8)
            }
        }
        .frame(minWidth: 300, maxWidth: .infinity, maxHeight: .infinity)
    }

    // MARK: Right: the person's path

    /// One row of the path.
    /// - Parameters:
    ///   - row: the path row.
    ///   - index: its place in the whole list, from 0 (for the spoken labels).
    private func pathRow(_ row: PathRow, index: Int) -> some View {
        let scene = model.scene(row.sceneId)
        let number = index + 1
        let seconds = (scene.map { row.angle >= 1 && row.angle <= $0.angleSeconds.count ? $0.angleSeconds[row.angle - 1] : $0.seconds }) ?? 0
        return HStack(spacing: 8) {
            Toggle("Use this scene", isOn: Binding(get: { row.ticked }, set: { model.setTicked(row.id, $0) }))
                .toggleStyle(.checkbox).labelsHidden()
                .accessibilityLabel("Use scene \(number) of your path")
            Text(model.position(of: row.id).map { "\($0)." } ?? "–").frame(width: 28, alignment: .trailing)
            DiscPicture(url: model.pictures["\(row.sceneId)|\(row.angle)"], error: model.pictureErrors["\(row.sceneId)|\(row.angle)"], width: 96, height: 54)
            VStack(alignment: .leading, spacing: 1) {
                Text(model.sceneName(row.sceneId)).bold()
                Text(DiscRules.clock(seconds))
                if !row.ticked { Text("Left out").font(.caption).foregroundStyle(.secondary) }
            }
            Spacer()
            if let scene, scene.angles > 1 {
                Picker("Angle", selection: Binding(get: { row.angle }, set: { model.setAngle(row.id, $0) })) {
                    ForEach(1...scene.angles, id: \.self) { Text("\($0)").tag($0) }
                }
                .frame(width: 110)
                .accessibilityLabel("Angle for scene \(number) of your path")
            }
        }
        .padding(.vertical, 3)
        .opacity(row.ticked ? 1 : 0.55)
        .contextMenu {
            Button("Move Up") { model.moveRow(row.id, by: -1) }
            Button("Move Down") { model.moveRow(row.id, by: 1) }
            Button("Use Again at End of List") { model.useAgain(row.id) }
            Button("Remove") { model.remove(row.id) }
        }
        .accessibilityElement(children: .contain)
        // The same choices for VoiceOver and keyboard users, who cannot drag.
        .accessibilityAction(named: "Move Up") { model.moveRow(row.id, by: -1) }
        .accessibilityAction(named: "Move Down") { model.moveRow(row.id, by: 1) }
        .accessibilityAction(named: "Use Again at End of List") { model.useAgain(row.id) }
        .accessibilityAction(named: "Remove") { model.remove(row.id) }
    }

    /// The controls above the path.
    private var pathControls: some View {
        HStack {
            Menu("Start From") {
                ForEach(model.startFromRows) { row in Button("Version \(row.number)") { model.startFrom(row.id) } }
            }
            .fixedSize()
            .help("Replace your path with the straight path of one version.")
            Button("Back to the Disc's Order") { model.backToDiscOrder() }
                .help("Put the rows in the order the disc has its scenes.")
            Spacer()
        }
    }

    /// The right column.
    private var pathColumn: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Your path").font(.headline)
            pathControls
            List {
                ForEach(Array(model.path.enumerated()), id: \.element.id) { index, row in
                    pathRow(row, index: index)
                }
                .onMove { model.move(from: $0, to: $1) }
            }
            .listStyle(.inset)
            Toggle("A chapter at every scene", isOn: $model.everyScene)
                .help("Put a chapter at the start of each scene, instead of the disc's own chapters.")
            Text(totalText).font(.callout).foregroundStyle(.secondary)
            ForEach(model.allProblems, id: \.self) { Text("Problem: \($0)").font(.callout).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true) }
            ForEach(model.engineCheck?.notes ?? [], id: \.self) { Text($0).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
        }
        .frame(minWidth: 360, maxWidth: .infinity, maxHeight: .infinity)
    }

    /// "Total 0:12:30 · 7 scenes · 5 chapters".
    private var totalText: String {
        let scenes = model.path.filter(\.ticked).count
        var text = "Total \(DiscRules.clock(model.pathSeconds)) · \(scenes) scene\(scenes == 1 ? "" : "s")"
        if let check = model.engineCheck { text += " · \(check.chapterCount) chapter\(check.chapterCount == 1 ? "" : "s")" }
        return text
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let version = model.sceneVersion {
                Text("Version \(version.number) · \(version.discLabel) · \(DiscRules.clock(version.seconds))").foregroundStyle(.secondary)
            }
            HSplitView {
                discColumn
                pathColumn
            }
            .frame(maxHeight: .infinity)
            .disabled(model.phase == .checking)
            // Where the file goes: read-only here; the list has the controls.
            if let plan = model.pathPlan, let folder = model.folder {
                Text("Saved as \(plan.name) in \(folder.path)").font(.callout).lineLimit(1).truncationMode(.middle)
            }
            Text("Change the format or folder in the list.").font(.caption).foregroundStyle(.secondary)
            if let problem = model.folderProblem { Text("Problem: \(problem)").font(.callout).foregroundStyle(.red) }
            if !model.message.isEmpty { Text(model.message).foregroundStyle(.red).textSelection(.enabled).fixedSize(horizontal: false, vertical: true) }
            Divider()
            HStack {
                if model.phase == .checking { ProgressView().controlSize(.small).accessibilityLabel("Checking your path"); Text("Checking your path…").foregroundStyle(.secondary) }
                if !model.canAddNow { Text("A job is running from a tab. Wait for it to finish.").font(.callout).foregroundStyle(.secondary) }
                Spacer()
                Button("Back to the List") { model.backToList() }.keyboardShortcut(.cancelAction).disabled(model.phase == .checking)
                Button("Add to Queue") { Task { await model.addPath() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!model.canAddPath)
            }
        }
        // Asked once when the path has joins the disc never plays one after the other; Add to Queue is the default (nothing is lost by a made join).
        .alert("Your path joins scenes the disc does not play one after the other",
               isPresented: Binding(get: { model.pendingNotes != nil }, set: { if !$0 { model.pendingNotes = nil } })) {
            Button("Add to Queue") { model.confirmNotes() }.keyboardShortcut(.defaultAction)
            Button("Go Back", role: .cancel) { model.pendingNotes = nil }
        } message: {
            Text((model.pendingNotes ?? []).joined(separator: "\n"))
        }
    }
}
