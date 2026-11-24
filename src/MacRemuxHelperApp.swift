import AppKit
import SwiftUI
import UniformTypeIdentifiers

private enum TrackTitleDefaults {
    static let video = "renameVideoTitles"
    static let audio = "renameAudioTitles"
    static let subtitle = "renameSubtitleTitles"

    static var selected: String {
        [(video, "video"), (audio, "audio"), (subtitle, "subtitle")]
            .filter { UserDefaults.standard.bool(forKey: $0.0) }
            .map { $0.1 }
            .joined(separator: ",")
    }
}

private struct AudioSettings: View {
    static let encoderKey = "preferredAACEncoder"
    static let vbrKey = "fdkAACVBRMode"
    @AppStorage(Self.encoderKey) private var encoder = "libfdk_aac"
    @AppStorage(Self.vbrKey) private var vbrMode = 3

    var body: some View {
        Form {
            Picker("Preferred AAC encoder", selection: $encoder) {
                Text("Fraunhofer FDK AAC (Default)").tag("libfdk_aac")
                Text("Apple AudioToolbox AAC").tag("aac_at")
            }
            Text("The app uses the other encoder if your preferred encoder is unavailable.")
                .font(.callout)
                .foregroundStyle(.secondary)
            Picker("FDK AAC VBR mode", selection: $vbrMode) {
                ForEach(1...5, id: \.self) { mode in
                    Text(mode == 3 ? "3 (Default)" : "\(mode)").tag(mode)
                }
            }
            Text("Applies when FDK AAC is used. Higher modes generally use more data.")
                .font(.callout)
                .foregroundStyle(.secondary)
        }
        .padding(20)
        .frame(width: 420)
    }
}

private struct TrackTitleSettings: View {
    @AppStorage(TrackTitleDefaults.video) private var video = false
    @AppStorage(TrackTitleDefaults.audio) private var audio = false
    @AppStorage(TrackTitleDefaults.subtitle) private var subtitle = false

    var body: some View {
        Form {
            Toggle("Rename video tracks", isOn: $video)
                .help("Use resolution and detected HDR formats for video titles.")
            Toggle("Rename audio tracks", isOn: $audio)
                .help("Name main audio tracks by language, codec and channel layout. Keep contextual secondary titles.")
            Toggle("Rename subtitle and caption tracks", isOn: $subtitle)
                .help("Name subtitles and captions by language and role, including SDH.")
            Text("These defaults apply to new queues and custom advanced remuxes. Saved presets use their own choices.")
                .font(.callout)
                .foregroundStyle(.secondary)
        }
        .padding(20)
        .frame(width: 420)
    }
}

private let appTitle = "MeedyaMuxer"

private let appVersion: String = {
    let info = Bundle.main.infoDictionary ?? [:]
    let version = info["CFBundleShortVersionString"] as? String ?? "unknown"
    let build = info["MacRemuxBuildID"] as? String ?? info["CFBundleVersion"] as? String
    return build.map { "v\(version) · build \($0)" } ?? "v\(version)"
}()

private struct RemuxJob: Encodable {
    let source: String
    let destination: String
    let subtitles: Bool
    let cea_formats: [Int]
    let aac: Bool
    let lossless_codecs: [String]
    let alac_sources: [String: Int]
    let audio_changes: Bool
    let titles: [String]
    let package: Bool
    let overwrite: Bool
    let trash_source_after_export: Bool
    let lookup: Bool
    let trickplay: Bool
    let catalog_artwork: Bool
    let hdr_streams: [HDRStreamJob]
}

private struct HDRStreamJob: Encodable {
    let stream: Int
    let generate_dolby_vision: String?
    let strip_dolby_vision: Bool
    let strip_hdr10plus: Bool
}

private struct HDRChoices: Equatable {
    var dolbyVisionFromHDR10Plus = false
    var dolbyVisionFromHDR10 = false
    var removeDolbyVision = false
    var removeHDR10Plus = false
}

private struct VideoHDRInspection: Decodable {
    let stream: Int
    let track: Int
    let summary: String
    let eligible: Set<String>
    let reasons: [String: String]
}

private struct QueueOptions {
    var format = "MP4"
    var includeSubtitles = true
    var cea608 = false
    var cea708 = false
    var aac = true {
        didSet {
            if aac && !oldValue { audioChanges = true }
        }
    }
    var addALAC = false
    var addFLAC = false
    var audioChanges = true
    var package = true
    var overwrite = true
    var trashSourceAfterExport = false
    var lookup = true
    var trickplay = true
    var catalogArtwork = true
    var renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
    var renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
    var renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)
    var hdr = HDRChoices()
    var hdrByStream: [Int: HDRChoices] = [:]

    func hdrJobs(for info: QueueInspection) -> [HDRStreamJob] {
        info.videoHdr.compactMap { video in
            let choices = hdrByStream[video.stream] ?? hdr
            let generate: String? = choices.dolbyVisionFromHDR10Plus && video.eligible.contains("dv-from-hdr10plus")
                ? "hdr10plus"
                : (choices.dolbyVisionFromHDR10 && video.eligible.contains("dv-from-hdr10") ? "hdr10" : nil)
            let stripDolbyVision = generate == nil && choices.removeDolbyVision && video.eligible.contains("strip-dv")
            let stripHDR10Plus = choices.removeHDR10Plus && video.eligible.contains("strip-hdr10plus")
            guard generate != nil || stripDolbyVision || stripHDR10Plus else { return nil }
            return HDRStreamJob(stream: video.stream, generate_dolby_vision: generate,
                                strip_dolby_vision: stripDolbyVision, strip_hdr10plus: stripHDR10Plus)
        }
    }

    func hdrLabels(for info: QueueInspection) -> [String] {
        var labels: [String] = []
        for job in hdrJobs(for: info) {
            var parts: [String] = []
            if job.generate_dolby_vision == "hdr10plus" { parts.append("DV 8.1 from HDR10+") }
            if job.generate_dolby_vision == "hdr10" { parts.append("DV 8.1 from HDR10") }
            if job.strip_dolby_vision { parts.append("Remove DV") }
            if job.strip_hdr10plus { parts.append("Remove HDR10+") }
            for part in parts where !labels.contains(part) { labels.append(part) }
        }
        return labels
    }

    func skippedDolbyVisionNote(for info: QueueInspection) -> String? {
        let embeddedCEA = format == "MKV" && includeSubtitles && (cea608 || cea708)
            && info.capabilities.contains("mkv-cea-source")
        let skipped = info.videoHdr.compactMap { video -> String? in
            let choices = hdrByStream[video.stream] ?? hdr
            let requested = [
                (choices.dolbyVisionFromHDR10Plus, "dv-from-hdr10plus"),
                (choices.dolbyVisionFromHDR10, "dv-from-hdr10"),
            ].filter(\.0).map(\.1)
            guard !requested.isEmpty else { return nil }
            if requested.contains(where: video.eligible.contains) {
                return embeddedCEA ? "This MKV job uses embedded CEA captions." : nil
            }
            let reason = requested.compactMap { video.reasons[$0] }.first
            if reason == "Already Dolby Vision." { return "Dolby Vision already present." }
            return reason ?? "The source does not support the selected conversion."
        }
        guard !skipped.isEmpty else { return nil }
        let reasons = Set(skipped)
        let detail = reasons.count == 1 ? skipped[0] : "See the per-track options for details."
        let tracks = info.videoHdr.count > 1 ? " on \(skipped.count) video track(s)" : ""
        return "Add Dolby Vision skipped\(tracks). \(detail)"
    }

    func losslessCodecs(for capabilities: Set<String>) -> [String] {
        [(addALAC, "alac"), (format == "MKV" && addFLAC, "flac")]
            .compactMap { enabled, codec in
                enabled && capabilities.contains("companion-" + codec) ? codec : nil
            }
    }
}

private struct ALACSourceGroup: Decodable, Identifiable {
    struct Track: Decodable, Identifiable {
        let id: Int
        let label: String
    }

    let id: String
    let label: String
    let choices: [Track]
}

private struct QueueInspection: Decodable {
    let capabilities: Set<String>
    let formatErrors: [String: [String: String]]
    let container: String
    let tracks: [String]
    let alacSourceGroups: [ALACSourceGroup]?
    let videoHdr: [VideoHDRInspection]

    func blocker(for options: QueueOptions) -> String? {
        formatErrors[options.format]?[options.includeSubtitles ? "keep" : "omit"]
    }
}

private struct HDRToggles: View {
    @Binding var choices: HDRChoices
    let available: (String) -> Bool
    let reason: (String) -> String?
    var showsApplicableChecksOnly = false

    private func checked(_ key: WritableKeyPath<HDRChoices, Bool>, _ action: String) -> Binding<Bool> {
        Binding(get: { choices[keyPath: key] && (!showsApplicableChecksOnly || available(action)) },
                set: { choices[keyPath: key] = $0 })
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Toggle("Add Dolby Vision 8.1 from HDR10+", isOn: checked(\.dolbyVisionFromHDR10Plus, "dv-from-hdr10plus"))
                .disabled(!available("dv-from-hdr10plus"))
                .help(reason("dv-from-hdr10plus") ?? "Generate Dolby Vision Profile 8.1 metadata from HDR10+ and keep HDR10+. The video is not re-encoded. Needs dovi_tool and hdr10plus_tool. The track title says Generated Dolby Vision.")
            Toggle("Add Dolby Vision 8.1 from HDR10", isOn: checked(\.dolbyVisionFromHDR10, "dv-from-hdr10"))
                .disabled(!available("dv-from-hdr10"))
                .help(reason("dv-from-hdr10") ?? "Generate Dolby Vision Profile 8.1 metadata from static HDR10 values. The video is not re-encoded. Needs dovi_tool. The track title says Generated Dolby Vision.")
            Toggle("Remove Dolby Vision (Keep HDR10 Base)", isOn: $choices.removeDolbyVision)
                .disabled(!available("strip-dv"))
                .help(reason("strip-dv") ?? "Remove Dolby Vision metadata and keep the HDR10 base layer. Profile 7 enhancement layers are discarded.")
            Toggle("Remove HDR10+ Metadata", isOn: $choices.removeHDR10Plus)
                .disabled(!available("strip-hdr10plus"))
                .help(reason("strip-hdr10plus") ?? "Remove HDR10+ dynamic metadata and keep the HDR10 base.")
        }
    }
}

private struct QueueOptionControls: View {
    @Binding var options: QueueOptions
    let mediaTypes: Set<String>
    let sameFormat: Bool
    var showsHDR = true

    private var hdrUnavailableReason: String? {
        options.format == "MKV" && options.includeSubtitles && (options.cea608 || options.cea708)
            && ceaUnavailableReason == nil ? "HDR conversion can't be combined with embedded MKV CEA yet." : nil
    }

    private var hdrToolsMissing: Bool {
        (mediaTypes.contains("hdr-dv-from-hdr10plus")
            && !(mediaTypes.contains("tool-dovi_tool") && mediaTypes.contains("tool-hdr10plus_tool")))
            || (mediaTypes.contains("hdr-dv-from-hdr10") && !mediaTypes.contains("tool-dovi_tool"))
    }

    private var ceaUnavailableReason: String? {
        if !options.includeSubtitles { return "Turn on Keep Subtitles and Captions to add CEA." }
        if options.format == "MKV" {
            if mediaTypes.contains("mkv-cea-source") { return nil }
            if mediaTypes.contains("embedded-cea") {
                return "Embedded CEA was detected and stays with the copied video."
            }
            return "Embedded CEA needs one compatible H.264 or HEVC video track and text subtitles."
        }
        return mediaTypes.contains("cea-source") ? nil : "Adding separate CEA tracks needs an eligible subtitle track."
    }

    var body: some View {
        HStack(alignment: .top, spacing: 24) {
            VStack(alignment: .leading, spacing: 5) {
                HStack {
                    Text("Container")
                    Picker("Container", selection: $options.format) {
                        Text("MP4").tag("MP4")
                        Text("MKV").tag("MKV")
                        Text("MOV").tag("MOV")
                    }
                    .labelsHidden()
                    .pickerStyle(.segmented)
                    .fixedSize()
                    .help("Choose the output container.")
                }
                Toggle("Rename Video Tracks", isOn: $options.renameVideo)
                    .help("Use resolution and detected HDR formats for video titles.")
                    .disabled(!mediaTypes.contains("video"))
                Toggle("Rename Audio Tracks", isOn: $options.renameAudio)
                    .help("Name main audio tracks by language, codec and layout. Keep contextual secondary titles.")
                    .disabled(!mediaTypes.contains("audio"))
                Toggle("Rename Subtitle and Caption Tracks", isOn: $options.renameSubtitles)
                    .help("Name subtitles and captions by language, codec and role.")
                    .disabled(!options.includeSubtitles || !mediaTypes.contains("subtitle"))
                Toggle("Keep Subtitles and Captions", isOn: $options.includeSubtitles)
                    .help("Copy supported subtitle and caption tracks, convert text for MP4 or MOV and retain bitmap sidecars. Captions embedded in copied video stay with the video.")
                    .disabled(!mediaTypes.contains("subtitle"))
                HStack(spacing: 12) {
                    Toggle(options.format == "MKV" ? "Embed CEA-608" : "Add CEA-608 Track", isOn: $options.cea608)
                    Toggle(options.format == "MKV" ? "Embed CEA-708" : "Add CEA-708 Track", isOn: $options.cea708)
                }
                .padding(.leading, 16)
                .disabled(ceaUnavailableReason != nil)
                .help(options.format == "MKV"
                      ? "Generate captions from text subtitles and write them into the copied video. Existing captions are protected."
                      : "Create separate MP4 or MOV caption tracks from eligible subtitles. Requires GStreamer.")
                if let note = ceaUnavailableReason ?? (options.format == "MKV"
                    ? "Up to 6 CEA-708 services and 2 CEA-608 channels. The full scan protects existing CEA." : nil) {
                    Text(note)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .padding(.leading, 16)
                }
                if showsHDR {
                    Text("Video HDR (copied video, no re-encode)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .padding(.top, 4)
                    HDRToggles(choices: $options.hdr,
                               available: { mediaTypes.contains("hdr-" + $0) },
                               reason: { _ in nil })
                        .disabled(hdrUnavailableReason != nil)
                    if let note = hdrUnavailableReason {
                        Text(note).font(.caption).foregroundStyle(.secondary)
                    } else if hdrToolsMissing {
                        Text("dovi_tool and hdr10plus_tool are offered for install when a single job runs. Queued runs skip conversions whose tools are missing.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            VStack(alignment: .leading, spacing: 5) {
                Toggle("Add AAC Companions When Needed", isOn: $options.aac)
                    .help("Pick one compatible AAC source per language and audio role. Prefer more channels, then lossless. Original tracks are kept.")
                    .disabled(!mediaTypes.contains("audio"))
                Toggle("Allow AAC Parameter Changes", isOn: $options.audioChanges)
                    .help("Allow lower sample rate, reduced encoder input precision or speaker relabelling. Use Advanced to approve a downmix.")
                    .disabled(!options.aac || !mediaTypes.contains("audio"))
                    .padding(.leading, 16)
                Toggle("Add ALAC Companions", isOn: $options.addALAC)
                    .help("Add ALAC from eligible lossless audio and keep the original track.")
                    .disabled(!mediaTypes.contains("companion-alac"))
                if options.format == "MKV" {
                    Toggle("Add FLAC Companions", isOn: $options.addFLAC)
                        .help("Add FLAC from eligible lossless audio and keep the original track.")
                        .disabled(!mediaTypes.contains("companion-flac"))
                }
                Toggle("Replace Same-Format Sources (Move Originals to Trash)", isOn: $options.overwrite)
                    .help("Verify same-container output before moving the original to Trash and saving under the original name.")
                    .disabled(!sameFormat)
                Toggle("Move Source to Trash After Export", isOn: $options.trashSourceAfterExport)
                    .help("For new copies, move the original to Trash only after the output and any sidecars are verified and saved.")
                Toggle("Save Tagged Media and Sidecars", isOn: $options.package)
                    .help("Embed native tags and save library files beside the output. MKV tagging requires MKVToolNix.")
                VStack(alignment: .leading, spacing: 5) {
                    Toggle("Look Up Catalog Metadata", isOn: $options.lookup)
                        .help("Search a provider and review its matches before applying one.")
                    Toggle("Download Catalog Artwork", isOn: $options.catalogArtwork)
                        .help("Download available artwork from the selected catalog match.")
                        .disabled(!options.lookup)
                    Toggle("Generate Jellyfin Trickplay", isOn: $options.trickplay)
                        .help("Create SDR JPEG previews for seeking in Jellyfin, including tone mapping compatible HDR video.")
                }
                .padding(.leading, 16)
                .disabled(!options.package)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .toggleStyle(.checkbox)
    }
}

private enum WorkerDiagnostics {
    static let folder = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/MacRemuxHelper", isDirectory: true)

    static func termination(_ worker: Process) -> String {
        if worker.terminationReason == .uncaughtSignal {
            let number = worker.terminationStatus
            let name = strsignal(number).map { String(cString: $0) } ?? "Unknown signal"
            return "Worker terminated by signal \(number) (\(name))."
        }
        return "Worker exited with status \(worker.terminationStatus)."
    }

    static func reason(_ error: Error) -> String {
        let error = error as NSError
        return "\(error.domain) code \(error.code): \(error.localizedDescription)"
    }

    static func record(_ operation: String, reason: String, output: String = "") -> String {
        let detail = "\(operation) failed. \(reason)"
        let captured = output.isEmpty ? "" : "\n\nRecent worker output:\n\(output.suffix(32_000))"
        let content = Data("\(Date()) \(appVersion) \(detail)\n\(captured)\n".utf8)
        let manager = FileManager.default
        let name = "worker-\(UUID().uuidString).log"
        for directory in [folder, manager.temporaryDirectory] {
            do {
                try manager.createDirectory(at: directory, withIntermediateDirectories: true,
                                            attributes: [.posixPermissions: 0o700])
                let file = directory.appendingPathComponent(name)
                if manager.createFile(atPath: file.path, contents: content,
                                      attributes: [.posixPermissions: 0o600]) {
                    return "\(detail)\nDiagnostic log: \(file.path)"
                }
            } catch {
                continue
            }
        }
        return "\(detail)\nCould not save a diagnostic log."
    }
}

private struct QueuedRemux: Identifiable {
    let id = UUID()
    let source: URL
    let folder: URL
    let destinationKey: String
    let trashesSourceAfterExport: Bool
    let settingsSummary: String
    let arguments: [String]
    var name: String { source.lastPathComponent }
}

private struct QueueRunProgress {
    let includesWaitingJobs: Bool
    var completed = 0
    var currentFraction = 0.0

    func fraction(unfinished: Int) -> Double {
        let total = completed + unfinished
        return total == 0 ? 0 : (Double(completed) + currentFraction) / Double(total)
    }
}

private enum WorkflowTab {
    case remuxing, joining, metadata
}

@MainActor
final class Workflow: ObservableObject {
    static let shared = Workflow()

    @Published fileprivate var tab: WorkflowTab = .remuxing
    @Published fileprivate var metadataSource: URL?
    @Published fileprivate var metadataStatus = ""
    @Published fileprivate var joinFormat = "mkv"
    @Published fileprivate var joinSources: [URL] = []
    @Published fileprivate var joinSelection: URL?
    @Published fileprivate var joinedFile: URL?
    @Published fileprivate var joining = false

    @Published private(set) var running = false
    @Published private(set) var inspecting = false
    @Published var dropTargeted = false
    private var loadingDrop = false
    private var toolsChecked = false
    @Published private(set) var inspectionFailures: [URL] = []
    @Published private(set) var status = "Add MKV, MP4 or MOV files to begin."
    @Published private(set) var transcript = ""
    @Published var followLog = true
    @Published private(set) var sources: [URL] = []
    @Published private(set) fileprivate var pendingJobs: [QueuedRemux] = []
    @Published private(set) fileprivate var activeJob: QueuedRemux?
    private var queueProgress: QueueRunProgress?
    private var reservedDestinations: Set<String> = []
    @Published private(set) fileprivate var inspections: [URL: QueueInspection] = [:]
    @Published fileprivate var logHeight: CGFloat = 130
    @Published fileprivate var destinationHeight: CGFloat = 0
    fileprivate var logHeightAtDragStart: CGFloat?
    @Published private(set) var progressValue = 0.0
    @Published private(set) var outputFolder: URL?
    @Published var useSourceFolder = false
    @Published private(set) var lastOutputFolders: [URL] = []
    @Published fileprivate var options = QueueOptions()
    @Published fileprivate var overrides: [URL: QueueOptions] = [:]
    @Published fileprivate var alacOverrides: [URL: [String: Int]] = [:]

    @Published fileprivate var editor: QueueEditorSelection?
    @Published fileprivate var draft = QueueOptions()

    var mediaTypes: Set<String> {
        Set(inspections.values.flatMap(\.capabilities))
    }
    var hasSameFormat: Bool { inspections.values.contains { $0.container == options.format } }
    var runnable: [URL] {
        sources.filter { source in
            guard let inspection = inspections[source] else { return false }
            return inspection.blocker(for: overrides[source] ?? options) == nil
        }
    }

    @Published private(set) var progressLabel = "Queue Progress"

    var canRemuxNow: Bool {
        !running && !inspecting && sources.count == 1 && runnable.count == 1
    }

    fileprivate func alacGroups(for source: URL) -> [ALACSourceGroup] {
        let selected = overrides[source] ?? options
        guard selected.addALAC, selected.format != "MKV",
              let inspection = inspections[source], inspection.blocker(for: selected) == nil else { return [] }
        return inspection.alacSourceGroups ?? []
    }

    func queueSummary(for source: URL) -> String {
        guard let info = inspections[source] else {
            return inspectionFailures.contains(source) ? "Inspection failed" : "Inspecting…"
        }
        let selected = overrides[source] ?? options
        if let blocker = info.blocker(for: selected) { return blocker }
        var choices = [selected.format]
        if info.capabilities.contains("embedded-cea") { choices.append("Embedded CEA detected") }
        if selected.includeSubtitles && info.capabilities.contains("subtitle") {
            choices.append("Keep subtitles")
            let captionCapability = selected.format == "MKV" ? "mkv-cea-source" : "cea-source"
            if info.capabilities.contains(captionCapability) {
                if selected.cea608 { choices.append("CEA-608") }
                if selected.cea708 { choices.append("CEA-708") }
            }
        }
        let hdrSummary = info.videoHdr.map(\.summary).filter { $0 != "SDR" }
        if !hdrSummary.isEmpty { choices.append(hdrSummary.joined(separator: " / ")) }
        if !(selected.format == "MKV" && selected.includeSubtitles && (selected.cea608 || selected.cea708)) {
            choices.append(contentsOf: selected.hdrLabels(for: info))
        }
        if selected.aac && info.capabilities.contains("audio") { choices.append("AAC if needed") }
        for codec in selected.losslessCodecs(for: info.capabilities) {
            choices.append(codec.uppercased() + " if needed")
        }
        if selected.overwrite && info.container == selected.format {
            choices.append("Replace original via Trash")
        } else if selected.trashSourceAfterExport {
            choices.append("Trash source after export")
        }
        if selected.package {
            choices.append("Tags and sidecars")
            if selected.lookup { choices.append("Catalog lookup") }
            if selected.trickplay { choices.append("Trickplay if supported") }
        }
        return choices.joined(separator: " · ")
    }

    func hdrApplicability(for source: URL) -> String? {
        guard let inspection = inspections[source] else { return nil }
        return (overrides[source] ?? options).skippedDolbyVisionNote(for: inspection)
    }

    private func selectMedia(multiple: Bool) -> [URL] {
        let picker = NSOpenPanel()
        picker.title = "Choose MKV, MP4 or MOV files"
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = multiple
        let defaults = UserDefaults.standard
        let key = "lastMediaDirectory"
        if let path = defaults.string(forKey: key),
           (try? URL(fileURLWithPath: path).resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
            picker.directoryURL = URL(fileURLWithPath: path, isDirectory: true)
        }
        guard picker.runModal() == .OK else { return [] }
        let files = picker.urls.filter { ["mkv", "mp4", "mov"].contains($0.pathExtension.lowercased()) }
        if let last = files.last {
            defaults.set(last.deletingLastPathComponent().path, forKey: key)
        }
        return files
    }

    func addFiles() {
        guard !loadingDrop else { return }
        enqueue(selectMedia(multiple: true))
    }

    func dropFiles(_ providers: [NSItemProvider]) -> Bool {
        guard !inspecting, !loadingDrop else { return false }
        let fileProviders = providers.filter { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }
        guard !fileProviders.isEmpty else { return false }
        loadingDrop = true
        let group = DispatchGroup()
        var files: [Int: URL] = [:]
        for (index, provider) in fileProviders.enumerated() {
            group.enter()
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
                let url = (item as? URL)
                    ?? (item as? Data).flatMap { URL(dataRepresentation: $0, relativeTo: nil) }
                DispatchQueue.main.async {
                    if let url { files[index] = url }
                    group.leave()
                }
            }
        }
        group.notify(queue: .main) {
            self.loadingDrop = false
            self.enqueue(files.keys.sorted().compactMap { files[$0] }, fromDrop: true)
        }
        return true
    }

    private func enqueue(_ files: [URL], fromDrop: Bool = false) {
        guard !inspecting else { return }
        let supported = files.filter {
            $0.isFileURL && ["mkv", "mp4", "mov"].contains($0.pathExtension.lowercased()) &&
                (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) != true
        }
        var queued = Set(sources.map { $0.standardizedFileURL })
        let added = supported.filter { queued.insert($0.standardizedFileURL).inserted }
        if fromDrop, let last = added.last {
            UserDefaults.standard.set(last.deletingLastPathComponent().path, forKey: "lastMediaDirectory")
        }
        if fromDrop && supported.isEmpty && !running {
            status = "Drop MKV, MP4 or MOV files to add them."
        }
        guard !added.isEmpty else { return }
        if sources.isEmpty && pendingJobs.isEmpty && activeJob == nil {
            options.renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
            options.renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
            options.renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)
        }
        sources.append(contentsOf: added)
        inspect(added)
    }

    func retryInspection() {
        inspect(inspectionFailures)
    }

    private func inspect(_ files: [URL]) {
        guard let script = engine else {
            inspectionFailures.append(contentsOf: files.filter { !inspectionFailures.contains($0) })
            status = "The app bundle is missing its remux engine."
            transcript.append(WorkerDiagnostics.record("Inspecting files", reason: status) + "\n")
            return
        }
        inspecting = true
        inspectionFailures.removeAll { files.contains($0) }
        Task {
            if !running, !(await checkTools(script)) {
                inspectionFailures.append(contentsOf: files)
                inspecting = false
                status = "Tool setup did not complete. Retry inspection when ready."
                return
            }
            let (results, failures) = await Task.detached {
                var found: [URL: QueueInspection] = [:]
                var failures: [(URL, String)] = []
                for url in files {
                    let worker = Process()
                    let pipe = Pipe()
                    worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                    worker.arguments = ["-B", "-X", "faulthandler", script.path, "--queue-inspect", url.path]
                    var environment = ProcessInfo.processInfo.environment
                    environment["MEEDYA_APP_VERSION"] = appVersion
                    worker.environment = environment
                    worker.standardOutput = pipe
                    worker.standardError = pipe
                    do {
                        try worker.run()
                        try? pipe.fileHandleForWriting.close()
                        let data = pipe.fileHandleForReading.readDataToEndOfFile()
                        worker.waitUntilExit()
                        if worker.terminationStatus == 0,
                           let result = try? JSONDecoder().decode(QueueInspection.self, from: data), !result.capabilities.isEmpty {
                            found[url] = result
                        } else {
                            let detail = String(decoding: data, as: UTF8.self)
                                .trimmingCharacters(in: .whitespacesAndNewlines)
                            let reason = worker.terminationStatus == 0
                                ? "The worker returned no usable track information."
                                : WorkerDiagnostics.termination(worker)
                            let diagnostic = WorkerDiagnostics.record("Inspecting \(url.lastPathComponent)",
                                                                      reason: reason, output: detail)
                            failures.append((url, detail.isEmpty ? diagnostic : "\(diagnostic)\n\(detail)"))
                        }
                    } catch {
                        let diagnostic = WorkerDiagnostics.record("Launching inspection for \(url.lastPathComponent)",
                                                                  reason: WorkerDiagnostics.reason(error))
                        failures.append((url, diagnostic))
                    }
                }
                return (found, failures)
            }.value
            inspections.merge(results) { _, latest in latest }
            for (url, detail) in failures {
                inspectionFailures.append(url)
                transcript.append("Could not inspect \(url.lastPathComponent):\n\(detail)\n")
            }
            inspecting = false
            if !running {
                status = inspectionFailures.isEmpty ? "Ready to add to queue." : "Could not inspect \(inspectionFailures.count) file(s)."
            }
        }
    }

    func clear() {
        sources.removeAll()
        inspections.removeAll()
        overrides.removeAll()
        alacOverrides.removeAll()
        inspectionFailures.removeAll()
        if !running {
            status = pendingJobs.isEmpty ? "Add MKV, MP4 or MOV files to begin." : "Queue ready."
        }
    }

    func removeSource(_ source: URL) {
        guard !inspecting else { return }
        removeSources([source])
        if !running {
            if sources.isEmpty {
                status = pendingJobs.isEmpty ? "Add MKV, MP4 or MOV files to begin." : "Queue ready."
            } else if inspectionFailures.isEmpty {
                status = "Ready to add to queue."
            } else {
                status = "Could not inspect \(inspectionFailures.count) file(s)."
            }
        }
    }

    private func removeSources(_ removed: Set<URL>) {
        sources.removeAll { removed.contains($0) }
        inspectionFailures.removeAll { removed.contains($0) }
        for source in removed {
            inspections.removeValue(forKey: source)
            overrides.removeValue(forKey: source)
            alacOverrides.removeValue(forKey: source)
        }
    }

    func removePendingJob(_ id: UUID) {
        guard !running else { return }
        guard let index = pendingJobs.firstIndex(where: { $0.id == id }) else { return }
        reservedDestinations.remove(pendingJobs.remove(at: index).destinationKey)
        if pendingJobs.isEmpty && sources.isEmpty { status = "Add MKV, MP4 or MOV files to begin." }
    }

    func openLogs() {
        let folder = WorkerDiagnostics.folder
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            NSWorkspace.shared.open(folder)
        } catch {
            status = error.localizedDescription
        }
    }

    func openOutput() {
        for folder in lastOutputFolders {
            NSWorkspace.shared.open(folder)
        }
    }

    private var engine: URL? {
        Bundle.main.url(forResource: "remux_helper", withExtension: "py")
    }

    func advanced() {
        guard !running, let script = engine else { return }
        let selected = sources.count == 1 ? sources : selectMedia(multiple: false)
        guard let source = selected.first else { return }
        running = true
        progressValue = 0
        transcript = ""
        status = source.lastPathComponent
        Task {
            let success = await run(script, arguments: [source.path], name: source.lastPathComponent) { _ in }
            status = success ? "Ready for another file." : "The operation failed. See the log."
            running = false
        }
    }

    func chooseMetadataSource() {
        guard !running, !inspecting, !joining,
              let source = selectMedia(multiple: false).first else { return }
        metadataSource = source
        metadataStatus = ""
    }

    func searchAndTag() {
        guard !running, !inspecting, !joining, let script = engine, let source = metadataSource else { return }
        running = true
        transcript = ""
        metadataStatus = "Looking up metadata for \(source.lastPathComponent)…"
        Task {
            let success = await run(script, arguments: ["--metadata", source.path], name: source.lastPathComponent) { _ in }
            metadataStatus = success ? "" : "The metadata operation failed. See the Run Log."
            running = false
        }
    }

    func chooseOutputFolder() {
        let picker = NSOpenPanel()
        picker.title = "Choose an output folder"
        picker.canChooseDirectories = true
        picker.canChooseFiles = false
        picker.canCreateDirectories = true
        picker.directoryURL = outputFolder
        guard picker.runModal() == .OK, let folder = picker.url else { return }
        outputFolder = folder
    }

    private func prepareJobs(_ ready: [URL]) -> [QueuedRemux] {
        guard !ready.isEmpty, !inspecting else { return [] }
        if !useSourceFolder && outputFolder == nil {
            chooseOutputFolder()
            guard outputFolder != nil else { return [] }
        }
        let jobs: [QueuedRemux] = ready.compactMap { source in
            guard let info = inspections[source] else { return nil }
            let selected = overrides[source] ?? options
            let sourceFolder = source.deletingLastPathComponent()
            let replacesOriginal = selected.overwrite && info.container == selected.format
            let trashesSource = selected.trashSourceAfterExport && !replacesOriginal
            let sourceKey = source.standardizedFileURL
            let overlaps = pendingJobs + (activeJob.map { [$0] } ?? [])
            if overlaps.contains(where: { $0.source.standardizedFileURL == sourceKey &&
                                         ($0.trashesSourceAfterExport || trashesSource) }) {
                transcript.append("Could not add \(source.lastPathComponent): another job still needs this source.\n")
                return nil
            }
            let folder = useSourceFolder || replacesOriginal ? sourceFolder : outputFolder ?? sourceFolder
            let folderKey = folder.resolvingSymlinksInPath().standardizedFileURL.path
            let types = info.capabilities
            let titles = [(selected.renameVideo, "video"), (selected.renameAudio, "audio"),
                          (selected.renameSubtitles, "subtitle")]
                .compactMap { $0.0 && types.contains($0.1) ? $0.1 : nil }
            let captionCapability = selected.format == "MKV" ? "mkv-cea-source" : "cea-source"
            let cea = selected.includeSubtitles && types.contains(captionCapability)
                ? [(selected.cea608, 608), (selected.cea708, 708)].compactMap { $0.0 ? $0.1 : nil } : []
            let hdr = selected.format == "MKV" && !cea.isEmpty ? [] : selected.hdrJobs(for: info)
            let stem = source.deletingPathExtension().lastPathComponent
            let ext = selected.format.lowercased()
            var sequence = 1
            let base = source.pathExtension.lowercased() == ext ? "\(stem) - remux" : stem
            var filename = "\(base).\(ext)"
            if replacesOriginal {
                let sourceKey = folderKey + "/" + source.lastPathComponent.lowercased()
                guard !reservedDestinations.contains(sourceKey) else {
                    transcript.append("Already queued for replacement: \(source.lastPathComponent)\n")
                    return nil
                }
            } else {
                while reservedDestinations.contains(folderKey + "/" + filename.lowercased())
                    || FileManager.default.fileExists(atPath: folder.appendingPathComponent(filename).path) {
                    sequence += 1
                    filename = "\(base) \(sequence).\(ext)"
                }
            }
            let job = RemuxJob(source: source.path, destination: folder.appendingPathComponent(filename).path,
                               subtitles: selected.includeSubtitles, cea_formats: cea,
                               aac: selected.aac && types.contains("audio"),
                               lossless_codecs: selected.losslessCodecs(for: types),
                               alac_sources: (alacOverrides[source] ?? [:]).filter { item in
                                   info.alacSourceGroups?.contains { group in
                                       group.id == item.key && group.choices.contains { $0.id == item.value }
                                   } ?? false
                               },
                               audio_changes: selected.audioChanges, titles: titles, package: selected.package,
                               overwrite: replacesOriginal, trash_source_after_export: trashesSource,
                               lookup: selected.lookup, trickplay: selected.trickplay, catalog_artwork: selected.catalogArtwork,
                               hdr_streams: hdr)
            guard let data = try? JSONEncoder().encode(job), let json = String(data: data, encoding: .utf8) else {
                return nil
            }
            let name = replacesOriginal ? source.lastPathComponent : filename
            let destinationKey = folderKey + "/" + name.lowercased()
            reservedDestinations.insert(destinationKey)
            return QueuedRemux(source: source, folder: folder,
                               destinationKey: destinationKey, trashesSourceAfterExport: trashesSource,
                               settingsSummary: [hdrApplicability(for: source), queueSummary(for: source)]
                                   .compactMap { $0 }.joined(separator: " · "),
                               arguments: ["--job", json])
        }
        removeSources(Set(jobs.map(\.source)))
        return jobs
    }

    func addToQueue() {
        appendToQueue(runnable)
    }

    func addFileToQueue(_ source: URL) {
        guard runnable.contains(source) else { return }
        appendToQueue([source])
    }

    private func appendToQueue(_ ready: [URL]) {
        let jobs = prepareJobs(ready)
        guard !jobs.isEmpty else { return }
        pendingJobs.append(contentsOf: jobs)
        if running {
            transcript.append("Added \(jobs.count) job(s) to the queue.\n")
            updateQueueProgress()
        } else {
            progressValue = 0
            status = "Queue ready."
        }
    }

    private func updateQueueProgress() {
        guard let progress = queueProgress else { return }
        let waiting = progress.includesWaitingJobs ? pendingJobs.count : 0
        progressValue = progress.fraction(unfinished: waiting + (activeJob == nil ? 0 : 1))
        NSApplication.shared.dockTile.badgeLabel = progressValue.formatted(.percent.precision(.fractionLength(0)))
        if let job = activeJob {
            status = progress.includesWaitingJobs
                ? "\(progress.completed + 1) of \(progress.completed + 1 + waiting) · \(job.name)"
                : "Remuxing \(job.name)"
        }
    }

    private func jobEngine() -> URL? {
        guard let script = engine else {
            status = "The app bundle is missing its remux engine."
            transcript.append(WorkerDiagnostics.record("Starting jobs", reason: status) + "\n")
            return nil
        }
        return script
    }

    private func checkTools(_ script: URL) async -> Bool {
        if toolsChecked { return true }
        let success = await run(script, arguments: ["--setup-tools"], name: "Tool setup") { _ in }
        toolsChecked = success
        return success
    }

    func setupTools() {
        guard !running, !inspecting, let script = jobEngine() else { return }
        inspecting = true
        toolsChecked = false
        status = "Checking media tools…"
        Task {
            let success = await checkTools(script)
            inspecting = false
            status = success ? "Media tool check complete." : "Tool setup did not complete. See the Run Log."
        }
    }

    func addJoinClips() {
        for clip in selectMedia(multiple: true) where !joinSources.contains(clip) {
            joinSources.append(clip)
        }
        if joinSelection == nil { joinSelection = joinSources.first }
    }

    func canMoveJoinClip(by offset: Int) -> Bool {
        guard let selected = joinSelection, let index = joinSources.firstIndex(of: selected) else { return false }
        return joinSources.indices.contains(index + offset)
    }

    func moveJoinClip(by offset: Int) {
        guard canMoveJoinClip(by: offset), let selected = joinSelection,
              let index = joinSources.firstIndex(of: selected) else { return }
        joinSources.swapAt(index, index + offset)
    }

    func removeJoinClip() {
        guard let selected = joinSelection, let index = joinSources.firstIndex(of: selected) else { return }
        joinSources.remove(at: index)
        joinSelection = joinSources.isEmpty ? nil : joinSources[min(index, joinSources.count - 1)]
    }

    func useJoinedFile() {
        guard !inspecting, let joinedFile else { return }
        tab = .remuxing
        enqueue([joinedFile])
    }

    func joinClips() {
        guard !running, !inspecting, !joinSources.isEmpty, let script = jobEngine() else { return }
        let panel = NSSavePanel()
        let format = joinFormat
        panel.title = "Save Joined \(format.uppercased())"
        panel.allowedContentTypes = [UTType(filenameExtension: format) ?? .data]
        panel.nameFieldStringValue = "Joined Clips.\(format)"
        panel.directoryURL = joinSources.first?.deletingLastPathComponent()
        guard panel.runModal() == .OK, let output = panel.url else { return }
        let options = ["sources": joinSources.map(\.path), "destination": output.path] as [String: Any]
        guard let data = try? JSONSerialization.data(withJSONObject: options),
              let json = String(data: data, encoding: .utf8) else { return }
        running = true
        joining = true
        joinedFile = nil
        progressValue = 0
        status = "Joining clips…"
        transcript = ""
        Task {
            guard await checkTools(script) else {
                status = "Tool setup did not complete. See the Run Log."
                joining = false
                running = false
                return
            }
            let success = await run(script, arguments: ["--join", json], name: output.lastPathComponent) { fraction in
                if fraction.isFinite { self.progressValue = min(1, max(self.progressValue, fraction)) }
            }
            status = success ? "Joined \(format.uppercased()) is ready." : "Joining failed. See the Run Log."
            if success { joinedFile = output }
            joining = false
            running = false
        }
    }

    func remuxNow() {
        guard canRemuxNow, let script = jobEngine(),
              let job = prepareJobs(runnable).first else { return }
        startRun(script, first: job)
    }

    func runQueue() {
        guard !running, !pendingJobs.isEmpty, let script = jobEngine() else { return }
        startRun(script)
    }

    private func startRun(_ script: URL, first: QueuedRemux? = nil) {
        let includesWaiting = first == nil
        running = true
        activeJob = first
        queueProgress = QueueRunProgress(includesWaitingJobs: includesWaiting)
        progressLabel = includesWaiting ? "Queue Progress" : "Remux Progress"
        lastOutputFolders = []
        transcript = ""
        updateQueueProgress()
        Task {
            var failures = 0
            var next = first
            while next != nil || (includesWaiting && !pendingJobs.isEmpty) {
                let job = next ?? pendingJobs.removeFirst()
                next = nil
                activeJob = job
                updateQueueProgress()
                let arguments = includesWaiting ? ["--batch"] + job.arguments : job.arguments
                let success = await run(script, arguments: arguments, name: job.name) { fraction in
                    guard fraction.isFinite, let progress = self.queueProgress else { return }
                    self.queueProgress?.currentFraction = min(1, max(progress.currentFraction, fraction))
                    self.updateQueueProgress()
                }
                if success {
                    if !lastOutputFolders.contains(job.folder) { lastOutputFolders.append(job.folder) }
                } else {
                    failures += 1
                }
                activeJob = nil
                queueProgress?.completed += 1
                queueProgress?.currentFraction = 0
                updateQueueProgress()
            }
            let count = queueProgress?.completed ?? 0
            NSApplication.shared.dockTile.badgeLabel = nil
            if includesWaiting {
                status = failures > 0 ? "\(failures) of \(count) jobs failed. See the log." : "Finished \(count) job(s)."
            } else {
                status = failures > 0 ? "Remux failed. See the log." : "Remux finished."
            }
            queueProgress = nil
            reservedDestinations = Set(pendingJobs.map(\.destinationKey))
            running = false
        }
    }

    private func run(_ script: URL, arguments: [String], name: String, update: (Double) -> Void) async -> Bool {
        let worker = Process()
        let pipe = Pipe()
        worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, "--settings-input"] + arguments
        let settingsPipe = Pipe()
        let credentials: TVDBCredentials
        do {
            credentials = try TVDBCredentials.load()
        } catch {
            transcript.append(WorkerDiagnostics.record("Reading TheTVDB settings from Keychain",
                                                        reason: WorkerDiagnostics.reason(error)) + "\n")
            credentials = TVDBCredentials()
        }
        var environment = ProcessInfo.processInfo.environment
        environment["MEEDYA_AAC_ENCODER"] = UserDefaults.standard.string(forKey: AudioSettings.encoderKey)
            ?? "libfdk_aac"
        let vbrMode = UserDefaults.standard.integer(forKey: AudioSettings.vbrKey)
        environment["MEEDYA_FDK_VBR"] = String((1...5).contains(vbrMode) ? vbrMode : 3)
        environment["MEEDYA_TITLE_DEFAULTS"] = TrackTitleDefaults.selected
        environment["MEEDYA_APP_VERSION"] = appVersion
        worker.environment = environment
        worker.currentDirectoryURL = script.deletingLastPathComponent()
        worker.standardInput = settingsPipe
        worker.standardOutput = pipe
        worker.standardError = pipe
        var workerOutput = ""
        var stage = "Launching the worker"
        do {
            var tmdb = ""
            do {
                tmdb = try TVDBCredentials.load(account: "TMDB").key
            } catch {
                transcript.append(WorkerDiagnostics.record("Reading TMDB settings from Keychain",
                                                            reason: WorkerDiagnostics.reason(error)) + "\n")
            }
            let settings = try JSONEncoder().encode([
                "key": credentials.key, "pin": credentials.pin, "tmdb": tmdb,
                "imdbDirectory": UserDefaults.standard.string(forKey: "imdbDatasetDirectory") ?? "",
            ])
            try worker.run()
            stage = "Sending app settings to the worker"
            try? pipe.fileHandleForWriting.close()
            try? settingsPipe.fileHandleForReading.close()
            do {
                defer { try? settingsPipe.fileHandleForWriting.close() }
                try settingsPipe.fileHandleForWriting.write(contentsOf: settings)
            }
            stage = "Reading worker output"
            for try await line in pipe.fileHandleForReading.bytes.lines {
                if line.hasPrefix("MEEDYA_PROGRESS="), let fraction = Double(line.dropFirst(16)) {
                    update(fraction)
                } else {
                    workerOutput.append(line + "\n")
                    if workerOutput.count > 40_000 { workerOutput = String(workerOutput.suffix(32_000)) }
                    transcript.append(line + "\n")
                    if transcript.count > 40_000 { transcript = String(transcript.suffix(32_000)) }
                    if line.hasPrefix("Metadata warning: "), !NSApplication.shared.isActive {
                        NSApplication.shared.requestUserAttention(.informationalRequest)
                    }
                }
            }
            worker.waitUntilExit()
            guard worker.terminationStatus != 0 else { return true }
            transcript.append(WorkerDiagnostics.record("Processing \(name)",
                                                        reason: WorkerDiagnostics.termination(worker),
                                                        output: workerOutput) + "\n")
            return false
        } catch {
            transcript.append(WorkerDiagnostics.record("\(stage) for \(name)",
                                                        reason: WorkerDiagnostics.reason(error),
                                                        output: workerOutput) + "\n")
            return false
        }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard Workflow.shared.running else { return .terminateNow }
        let alert = NSAlert()
        alert.messageText = "A workflow is still open"
        alert.informativeText = "Finish the operation or cancel its current prompt before quitting."
        alert.runModal()
        return .terminateCancel
    }
}

private struct QueueFileEditor: View {
    let source: URL
    let inspection: QueueInspection
    @Binding var options: QueueOptions
    let apply: (QueueOptions?) -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Options for This File").font(.headline)
                Text(source.lastPathComponent)
                    .fontWeight(.semibold)
                    .textSelection(.enabled)
                Text(source.deletingLastPathComponent().path)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help(source.path)
            }
            if let blocker = inspection.blocker(for: options) {
                Text(blocker).foregroundStyle(.red)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    DisclosureGroup("Detected Tracks") {
                        Text(inspection.tracks.joined(separator: "\n")).font(.callout)
                    }
                    if inspection.videoHdr.contains(where: { $0.summary != "SDR" }) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Video HDR (copied video, no re-encode)").font(.headline)
                            ForEach(inspection.videoHdr, id: \.stream) { video in
                                VStack(alignment: .leading, spacing: 4) {
                                    Text("Track \(video.track): \(video.summary)").font(.callout)
                                    HDRToggles(
                                        choices: Binding(
                                            get: { options.hdrByStream[video.stream] ?? options.hdr },
                                            set: { options.hdrByStream[video.stream] = $0 }),
                                        available: { video.eligible.contains($0) },
                                        reason: { video.reasons[$0] },
                                        showsApplicableChecksOnly: true)
                                        .padding(.leading, 16)
                                }
                            }
                            if let note = options.skippedDolbyVisionNote(for: inspection) {
                                Text(note).font(.caption).foregroundStyle(.secondary)
                            }
                            if options.format == "MKV" && options.includeSubtitles && (options.cea608 || options.cea708) {
                                Text("HDR conversion can't be combined with embedded MKV CEA yet.")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    QueueOptionControls(options: $options, mediaTypes: inspection.capabilities,
                                        sameFormat: inspection.container == options.format, showsHDR: false)
                }
            }
            HStack {
                Button("Use Batch Defaults") { apply(nil); dismiss() }
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Save for This File") { apply(options); dismiss() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 560, height: 680)
    }
}

private struct QueueEditorSelection: Identifiable {
    let source: URL
    var id: URL { source }
}

private struct RemuxLogPane: View {
    let transcript: String
    @Binding var follow: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Run Log").font(.headline)
                Spacer()
                Toggle("Follow Output", isOn: $follow).toggleStyle(.checkbox)
            }
            ScrollViewReader { reader in
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        Text(transcript.isEmpty ? "Output will appear here when a remux starts." : transcript)
                            .font(.system(.caption, design: .monospaced))
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Color.clear.frame(height: 1).id("log-end")
                    }
                }
                .onChange(of: transcript) { _ in
                    if follow { reader.scrollTo("log-end", anchor: .bottom) }
                }
                .onChange(of: follow) { enabled in
                    if enabled { reader.scrollTo("log-end", anchor: .bottom) }
                }
                .accessibilityLabel("Run log output")
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

private struct DestinationHeightKey: PreferenceKey {
    static let defaultValue: CGFloat = 0

    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = max(value, nextValue())
    }
}

@main
struct MacRemuxHelperApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var workflow = Workflow.shared

    init() {
        AppIdentity.migratePreferences()
    }

    private var queueStatus: some View {
        Text(workflow.inspecting && !workflow.running ? "Inspecting files…" : workflow.status)
    }

    private var queueActions: some View {
        HStack {
            if !workflow.inspectionFailures.isEmpty {
                Button("Retry Inspection", action: workflow.retryInspection)
                    .disabled(workflow.inspecting)
            }
            Button(workflow.lastOutputFolders.count > 1 ? "Open Output Folders" : "Open Output Folder",
                   action: workflow.openOutput)
                .disabled(workflow.lastOutputFolders.isEmpty || workflow.running)
            primaryWorkflowButton(Button("Remux Now", action: workflow.remuxNow))
                .keyboardShortcut(workflow.canRemuxNow ? .defaultAction : nil)
                .disabled(!workflow.canRemuxNow)
            Button("Queue Ready Files", action: workflow.addToQueue)
                .help("Queue all ready input files with their current options and destination.")
                .disabled(workflow.runnable.isEmpty || workflow.inspecting)
            primaryWorkflowButton(Button("Run Queue", action: workflow.runQueue))
                .keyboardShortcut(workflow.canRemuxNow ? nil : .defaultAction)
                .disabled(workflow.pendingJobs.isEmpty || workflow.running)
        }
    }

    private var queueToolbar: some View {
        HStack {
            Button("Add Files…", action: workflow.addFiles).keyboardShortcut("o")
                .disabled(workflow.inspecting)
            Button("Clear Input Files", action: workflow.clear).disabled(workflow.sources.isEmpty || workflow.inspecting)
            Spacer()
            Button("Advanced…", action: workflow.advanced)
                .disabled(workflow.running || workflow.inspecting)
            Button("Set Up Tools…", action: workflow.setupTools)
                .disabled(workflow.running || workflow.inspecting)
            Button("Open Logs", action: workflow.openLogs)
        }
    }

    private var fileListHeight: CGFloat {
        let rows = min(workflow.sources.count, 3) * 64
        let pickers = workflow.sources.reduce(0) { $0 + workflow.alacGroups(for: $1).count }
        return CGFloat(min(182, rows + pickers * 28))
    }

    private var queueContents: some View {
        VStack(alignment: .leading, spacing: 10) {
            if workflow.sources.isEmpty || workflow.dropTargeted {
                Label("Drop MKV, MP4 or MOV files here", systemImage: "arrow.down.to.line")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity)
                    .padding(8)
                    .background(workflow.dropTargeted ? Color.accentColor.opacity(0.15) : Color.clear)
                    .overlay {
                        RoundedRectangle(cornerRadius: 8)
                            .strokeBorder(Color.secondary.opacity(0.4),
                                          style: StrokeStyle(lineWidth: 1, dash: [4]))
                    }
            }
            if !workflow.sources.isEmpty {
                Text("Input Files · \(workflow.sources.count)").font(.headline)
                ScrollView {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(workflow.sources, id: \.self) { source in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack(alignment: .top) {
                                    VStack(alignment: .leading, spacing: 2) {
                                        HStack(spacing: 6) {
                                            Text(source.lastPathComponent)
                                                .fontWeight(.medium)
                                                .lineLimit(1)
                                                .truncationMode(.middle)
                                                .help(source.path)
                                            Text(workflow.overrides[source] == nil ? "Batch Defaults" : "Custom")
                                                .font(.caption2)
                                                .padding(.horizontal, 5)
                                                .padding(.vertical, 2)
                                                .background(
                                                    workflow.overrides[source] == nil ? .secondary.opacity(0.12)
                                                        : Color.accentColor.opacity(0.2),
                                                    in: Capsule()
                                                )
                                                .fixedSize()
                                        }
                                        Text(workflow.queueSummary(for: source))
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                            .lineLimit(1)
                                            .truncationMode(.tail)
                                            .help(workflow.queueSummary(for: source))
                                        if let note = workflow.hdrApplicability(for: source) {
                                            Text(note)
                                                .font(.caption)
                                                .foregroundStyle(.secondary)
                                                .lineLimit(1)
                                                .help(note)
                                        }
                                    }
                                    Spacer()
                                    Button("Edit Options…") {
                                        workflow.draft = workflow.overrides[source] ?? workflow.options
                                        workflow.editor = QueueEditorSelection(source: source)
                                    }
                                    .disabled(workflow.inspections[source] == nil)
                                    .accessibilityLabel("Edit options for \(source.lastPathComponent)")
                                    Button("Queue File") {
                                        workflow.addFileToQueue(source)
                                    }
                                    .disabled(!workflow.runnable.contains(source))
                                    .accessibilityLabel("Queue \(source.lastPathComponent)")
                                    .help("Queue this file only")
                                    Button {
                                        workflow.removeSource(source)
                                    } label: {
                                        Image(systemName: "xmark")
                                    }
                                    .accessibilityLabel("Remove \(source.lastPathComponent) from Remuxing")
                                    .help("Remove this file from the list")
                                }
                                ForEach(workflow.alacGroups(for: source)) { group in
                                    if let preferred = group.choices.first {
                                        Picker("ALAC source · \(group.label)", selection: Binding(
                                            get: {
                                                let selected = workflow.alacOverrides[source]?[group.id]
                                                return group.choices.first { $0.id == selected }?.id ?? preferred.id
                                            },
                                            set: { workflow.alacOverrides[source, default: [:]][group.id] = $0 }
                                        )) {
                                            ForEach(group.choices) { track in
                                                Text(track.label).tag(track.id)
                                            }
                                        }
                                        .pickerStyle(.menu)
                                        .controlSize(.small)
                                    }
                                }
                            }
                            .padding(6)
                            .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 6))
                        }
                    }
                }
                .accessibilityLabel("Files to add")
                .frame(height: fileListHeight)

                GroupBox {
                    let count = workflow.sources.count - workflow.overrides.count
                    VStack(alignment: .leading, spacing: 8) {
                        Text("\(count) of \(workflow.sources.count) input files use these defaults.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        if workflow.options.hdr.dolbyVisionFromHDR10Plus || workflow.options.hdr.dolbyVisionFromHDR10 {
                            Text("Dolby Vision is only added to eligible video tracks.")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        QueueOptionControls(options: $workflow.options, mediaTypes: workflow.mediaTypes,
                                            sameFormat: workflow.hasSameFormat)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                } label: {
                    Text("Batch Defaults").font(.headline)
                }
            }
        }
        .disabled(workflow.inspecting)
    }

    private var destinationAndActions: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text("New Job Destination").font(.caption).foregroundStyle(.secondary)
                Toggle("Save in Same Folder as Source", isOn: $workflow.useSourceFolder)
                Button("Choose Output Folder…", action: workflow.chooseOutputFolder)
                    .disabled(workflow.useSourceFolder)
                if let folder = workflow.outputFolder {
                    Text(folder.path)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .foregroundStyle(.secondary)
                        .help(folder.path)
                }
            }

            ViewThatFits(in: .horizontal) {
                HStack {
                    queueStatus.fixedSize(horizontal: true, vertical: false)
                    Spacer()
                    queueActions
                }
                VStack(alignment: .leading, spacing: 7) {
                    queueStatus
                    queueActions
                }
            }
            if workflow.activeJob != nil || workflow.progressValue > 0 {
                ProgressView(value: workflow.progressValue) {
                    Text(workflow.progressLabel)
                } currentValueLabel: {
                    Text(workflow.progressValue, format: .percent.precision(.fractionLength(0)))
                        .monospacedDigit()
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 9)
    }

    private var pendingQueue: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Queued Jobs · \(workflow.pendingJobs.count) waiting")
                .font(.headline)
            Text("Each job keeps the options it had when queued.")
                .font(.caption)
                .foregroundStyle(.secondary)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 4) {
                    ForEach(workflow.pendingJobs) { job in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(job.name).lineLimit(1).truncationMode(.middle)
                                Text(job.settingsSummary).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                            .help(job.source.path + "\n" + job.settingsSummary)
                            Spacer()
                            Button {
                                workflow.removePendingJob(job.id)
                            } label: {
                                Image(systemName: "minus.circle")
                            }
                            .buttonStyle(.borderless)
                            .accessibilityLabel("Remove \(job.name) from queue")
                            .disabled(workflow.running)
                        }
                    }
                }
            }
            .frame(height: workflow.pendingJobs.count == 1 ? 31 : 66)
            .accessibilityLabel("Waiting jobs")
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 7)
    }

    @ViewBuilder
    private func primaryWorkflowButton(_ button: Button<Text>) -> some View {
        #if compiler(>=6.2)
        if #available(macOS 26.0, *) {
            button.buttonStyle(.glassProminent)
        } else {
            button.buttonStyle(.borderedProminent)
        }
        #else
        button.buttonStyle(.borderedProminent)
        #endif
    }

    private var joiningPane: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Button("Add Clips…", action: workflow.addJoinClips)
                Button { workflow.moveJoinClip(by: -1) } label: { Image(systemName: "arrow.up") }
                    .disabled(!workflow.canMoveJoinClip(by: -1))
                    .help("Move selected clip up")
                    .accessibilityLabel("Move selected clip up")
                Button { workflow.moveJoinClip(by: 1) } label: { Image(systemName: "arrow.down") }
                    .disabled(!workflow.canMoveJoinClip(by: 1))
                    .help("Move selected clip down")
                    .accessibilityLabel("Move selected clip down")
                Button("Remove", action: workflow.removeJoinClip).disabled(workflow.joinSelection == nil)
                Spacer()
                Button("Set Up Tools…", action: workflow.setupTools)
                    .disabled(workflow.running || workflow.inspecting)
            }
            .disabled(workflow.joining)
            List(selection: $workflow.joinSelection) {
                ForEach(Array(workflow.joinSources.enumerated()), id: \.element) { index, clip in
                    HStack {
                        Text("\(index + 1).").monospacedDigit().foregroundStyle(.secondary)
                        VStack(alignment: .leading) {
                            Text(clip.lastPathComponent).lineLimit(1)
                            Text(clip.deletingLastPathComponent().path)
                                .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                .truncationMode(.middle)
                        }
                    }
                    .tag(clip)
                }
            }
            .overlay {
                if workflow.joinSources.isEmpty {
                    Text("Add MKV, MP4 or MOV clips to join in order.")
                        .foregroundStyle(.secondary)
                        .allowsHitTesting(false)
                }
            }
            HStack {
                Picker("Output", selection: $workflow.joinFormat) {
                    Text("MKV").tag("mkv")
                    Text("MP4").tag("mp4")
                    Text("MOV").tag("mov")
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 240)
                .disabled(workflow.joining)
                if workflow.joining || workflow.joinedFile != nil { ProgressView(value: workflow.progressValue) }
                Spacer()
                if workflow.joinedFile != nil {
                    Button("Add Output to Remuxing", action: workflow.useJoinedFile)
                        .disabled(workflow.running || workflow.inspecting)
                        .help("Add the joined file to the existing Remuxing input list")
                }
                primaryWorkflowButton(Button("Join Clips…", action: workflow.joinClips))
                    .disabled(workflow.running || workflow.inspecting || workflow.joinSources.isEmpty)
            }
            Text(workflow.status).font(.caption)
            Divider()
            RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                .frame(height: 130)
        }
        .padding(16)
    }

    private var metadataPane: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Search movie and TV catalogs for an existing MKV, MP4 or MOV. Review the match before saving a tagged copy and library sidecars. The original stays in place.")
                .fixedSize(horizontal: false, vertical: true)
            HStack(alignment: .top, spacing: 12) {
                Button("Choose File…", action: workflow.chooseMetadataSource)
                    .disabled(workflow.running || workflow.inspecting || workflow.joining)
                if let source = workflow.metadataSource {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(source.lastPathComponent).fontWeight(.medium)
                        Text(source.deletingLastPathComponent().path)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    .textSelection(.enabled)
                }
                Spacer()
                primaryWorkflowButton(Button("Look Up & Tag…", action: workflow.searchAndTag))
                    .disabled(workflow.running || workflow.inspecting || workflow.joining || workflow.metadataSource == nil)
            }
            if !workflow.metadataStatus.isEmpty {
                Text(workflow.metadataStatus).font(.caption)
            }
            Divider()
            RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                .frame(minHeight: 130)
        }
        .padding(16)
    }

    var body: some Scene {
        Window(appTitle, id: "main") {
            VStack(spacing: 0) {
                Picker("Workflow", selection: $workflow.tab) {
                    Text("Remuxing").tag(WorkflowTab.remuxing)
                    Text("Joining").tag(WorkflowTab.joining)
                    Text("Metadata").tag(WorkflowTab.metadata)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(maxWidth: 360)
                .padding(.vertical, 8)
                Divider()
                switch workflow.tab {
                case .joining:
                    joiningPane
                case .metadata:
                    metadataPane
                case .remuxing:
                    queueToolbar
                        .padding(.horizontal, 16)
                        .padding(.vertical, 10)
                    GeometryReader { geometry in
                        let limits = CGFloat(90)...max(90, geometry.size.height - workflow.destinationHeight - 135)
                        let visibleHeight = min(limits.upperBound, max(limits.lowerBound, workflow.logHeight))
                        VStack(spacing: 0) {
                            ScrollView {
                                queueContents
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(.horizontal, 16)
                                    .padding(.bottom, 10)
                            }
                            .accessibilityLabel("Queue and shared options")
                            .frame(minHeight: 0, maxHeight: .infinity)
                            if !workflow.pendingJobs.isEmpty {
                                Divider()
                                pendingQueue
                            }
                            ZStack {
                                Divider()
                                Capsule()
                                    .fill(.secondary)
                                    .frame(width: 28, height: 3)
                            }
                            .frame(height: 9)
                            .contentShape(Rectangle())
                            .help("Drag to adjust the height of the Run Log.")
                            .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
                                .onChanged { value in
                                    if workflow.logHeightAtDragStart == nil { workflow.logHeightAtDragStart = visibleHeight }
                                    let start = workflow.logHeightAtDragStart ?? visibleHeight
                                    workflow.logHeight = min(limits.upperBound, max(limits.lowerBound, start - value.translation.height))
                                }
                                .onEnded { _ in workflow.logHeightAtDragStart = nil })
                            .accessibilityLabel("Run Log height")
                            .accessibilityValue("\(Int(visibleHeight)) points")
                            .accessibilityAdjustableAction { direction in
                                let change: CGFloat
                                switch direction {
                                case .increment: change = 24
                                case .decrement: change = -24
                                @unknown default: return
                                }
                                workflow.logHeight = min(limits.upperBound, max(limits.lowerBound, visibleHeight + change))
                            }
                            destinationAndActions
                                .fixedSize(horizontal: false, vertical: true)
                                .background {
                                    GeometryReader { controls in
                                        Color.clear.preference(key: DestinationHeightKey.self, value: controls.size.height)
                                    }
                                }
                            Divider()
                            RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                                .frame(height: visibleHeight)
                        }
                        .onPreferenceChange(DestinationHeightKey.self) { workflow.destinationHeight = $0 }
                    }
                }
                Divider()
                Text(appVersion)
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 5)
            }
            .frame(minWidth: 580, minHeight: 500, alignment: .topLeading)
            .onDrop(of: [.fileURL], isTargeted: $workflow.dropTargeted, perform: { workflow.tab == .remuxing && workflow.dropFiles($0) })
            .sheet(item: $workflow.editor) { selection in
                if let inspection = workflow.inspections[selection.source] {
                    QueueFileEditor(source: selection.source, inspection: inspection,
                                    options: $workflow.draft) {
                        workflow.overrides[selection.source] = $0
                    }
                }
            }
        }
        .defaultSize(width: 760, height: 620)
        Settings {
            TabView {
                TrackTitleSettings().tabItem { Label("Track Titles", systemImage: "tag") }
                AudioSettings().tabItem { Label("Audio", systemImage: "waveform") }
                CatalogSettings().tabItem { Label("Catalogs", systemImage: "tv") }
                CatalogCredits().tabItem { Label("Credits", systemImage: "info.circle") }
            }
        }
    }
}
