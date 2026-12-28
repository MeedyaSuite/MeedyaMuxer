// The one table of option names for the Remuxing panels (D-530): the everyday title, the small 'i' note and the technical name.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Pure text only: no window, no settings. The panels (OptionControls.swift, FileOptionsEditor.swift, the Settings page) and the
// reasons in OptionApplicability.swift all read their names from here, so a rename is made in one place and tests can check that
// every option has a title, a note and a technical name (tests/test_option_text.py).
import Foundation

/// The words for one option: what it is called, what it does in plain words, and the name an engineer would use for it.
struct OptionTextEntry: Equatable {
    /// The everyday name shown next to the tick box.
    let title: String
    /// What the option does, in plain words; shown in the small 'i' popover.
    let note: String
    /// The technical name, kept in the note so nothing is lost for a person who knows the format (D-530).
    let technical: String

    /// The whole 'i' text: the note, then the technical name on its own line.
    var detail: String { note + "\n\nTechnical name: " + technical + "." }
}

/// Every option's words in one place (D-530). Names the owner chose are kept exactly; the rest follow the same everyday style.
enum OptionText {
    /// Rename Video Tracks (unchanged name).
    static let renameVideo = OptionTextEntry(
        title: "Rename Video Tracks",
        note: "Gives each video track a clear name made from its size and HDR kind, for example \"4K Dolby Vision\". Only the name changes; the picture is not touched.",
        technical: "Video track title from resolution and HDR format")
    /// Rename Audio Tracks (unchanged name).
    static let renameAudio = OptionTextEntry(
        title: "Rename Audio Tracks",
        note: "Names the main sound tracks by language, sound type and speaker layout. Names that explain a special track, such as a commentary, are kept.",
        technical: "Audio track title from language, codec and channel layout")
    /// Rename Subtitle and Caption Tracks (unchanged name).
    static let renameSubtitles = OptionTextEntry(
        title: "Rename Subtitle and Caption Tracks",
        note: "Names each subtitle or caption track by its language and what it is for, such as forced or for the deaf and hard of hearing.",
        technical: "Subtitle track title from language, codec and role")
    /// Keep Subtitles and Captions (unchanged name).
    static let keepSubtitles = OptionTextEntry(
        title: "Keep Subtitles and Captions",
        note: "Copies the subtitles into the new file. Text subtitles are converted when MP4 or MOV needs a different kind; picture subtitles from a disc are kept as separate files beside the output. Captions hidden inside the video stay with the video.",
        technical: "Subtitle and caption stream copy (bitmap subtitles as sidecars)")
    /// Add closed captions (CEA-608).
    static let cea608 = OptionTextEntry(
        title: "Add closed captions (CEA-608)",
        note: "Makes closed captions for players and TVs that show them, from your text subtitles. In MKV they are written into the video itself; in MP4 and MOV they become a separate caption track. Captions already there are kept as they are.",
        technical: "CEA-608 (line 21) captions, embedded in MKV video or a separate MP4 or MOV caption track")
    /// Add closed captions (CEA-708).
    static let cea708 = OptionTextEntry(
        title: "Add closed captions (CEA-708)",
        note: "The newer kind of closed captions, with more languages and styles than CEA-608. In MKV they are written into the video itself; in MP4 and MOV they become a separate caption track. Captions already there are kept as they are.",
        technical: "CEA-708 (DTVCC) captions, embedded in MKV video or a separate MP4 or MOV caption track")
    /// Add an AAC copy of the sound for players that need it.
    static let aac = OptionTextEntry(
        title: "Add an AAC copy of the sound for players that need it",
        note: "Some players and devices cannot play every kind of sound. This adds a normal AAC version of the best sound for each language, only where one is missing. The original sound tracks are always kept.",
        technical: "AAC companion track")
    /// Allow small changes in the AAC copy.
    static let audioChanges = OptionTextEntry(
        title: "Allow small changes in the AAC copy",
        note: "Lets the AAC copy use a lower sample rate, a slightly lower number precision, or relabelled speakers when the original cannot be copied exactly. A mix with fewer speakers is only made if you approve it in Advanced.",
        technical: "AAC parameter changes: sample rate, encoder input precision, channel-layout relabelling")
    /// Add a lossless copy for Apple devices (ALAC).
    static let alac = OptionTextEntry(
        title: "Add a lossless copy for Apple devices (ALAC)",
        note: "Adds a copy of a lossless sound track in Apple's lossless format, so Apple devices and apps can play it with no loss of quality. The original track is kept.",
        technical: "ALAC (Apple Lossless) companion track")
    /// Add a lossless copy for other players (FLAC).
    static let flac = OptionTextEntry(
        title: "Add a lossless copy for other players (FLAC)",
        note: "Adds a copy of a lossless sound track in the open FLAC format, which most non-Apple players understand. The original track is kept. MOV cannot hold FLAC.",
        technical: "FLAC companion track")
    /// Also save a separate Eclipsa Audio (IAMF) copy.
    static let iamf = OptionTextEntry(
        title: "Also save a separate Eclipsa Audio (IAMF) copy",
        note: "Also makes a separate file with the best surround sound in Eclipsa Audio, saved with the same name and _IAMF.mp4. The normal output is made as usual and the original is never changed. A copy that is not exact is shown to you first.",
        technical: "IAMF (Immersive Audio Model and Formats) copy in a separate MP4")
    /// Also put Eclipsa Audio (IAMF) sound inside the MP4.
    static let iamfInMovie = OptionTextEntry(
        title: "Also put Eclipsa Audio (IAMF) sound inside the MP4",
        note: "Adds the Eclipsa Audio sound to the new MP4 as an extra track after the normal sound, never the one played first, so players that cannot use it play the movie as usual. MP4 only. A new file is always made and the original is never changed.",
        technical: "IAMF extra audio track inside the MP4")
    /// Replace the original when the format stays the same (original goes to the Trash).
    static let replaceSources = OptionTextEntry(
        title: "Replace the original when the format stays the same (original goes to the Trash)",
        note: "When the new file is in the same format as the original (for example MKV to MKV), the new file is checked first, then it takes the original's name and the original goes to the Trash. Off unless you turn it on.",
        technical: "Replace same-format sources (original moved to Trash)")
    /// Move the original to the Trash after a new copy is saved.
    static let trashSource = OptionTextEntry(
        title: "Move the original to the Trash after a new copy is saved",
        note: "Once the new file and any extra files have been checked and saved, the original goes to the Trash. Nothing is moved if anything fails.",
        technical: "Move source to Trash after export")
    /// Save tags, artwork and library files.
    static let package = OptionTextEntry(
        title: "Save tags, artwork and library files",
        note: "Writes the title, year and other details into the new file and saves the extra files media libraries like, beside it: artwork and information files. MKV tags need MKVToolNix.",
        technical: "Tagged media with sidecars (native tags, NFO, artwork)")
    /// Look up film and TV details online.
    static let lookup = OptionTextEntry(
        title: "Look up film and TV details online",
        note: "Searches the film and TV catalogs you chose in Settings for this title and lets you review the matches before one is used. Only the title and year are sent.",
        technical: "Catalog metadata lookup")
    /// Download artwork for the match.
    static let catalogArtwork = OptionTextEntry(
        title: "Download artwork for the match",
        note: "Downloads the posters and other pictures that go with the catalog match you pick.",
        technical: "Catalog artwork download")
    /// Make preview pictures for Jellyfin.
    static let trickplay = OptionTextEntry(
        title: "Make preview pictures for Jellyfin",
        note: "Makes small pictures along the film so Jellyfin can show a preview while you drag the seek bar. HDR video is shown with ordinary colours in them.",
        technical: "Jellyfin trickplay images (tone-mapped JPEG sheets)")
    /// Look Up Music (MusicBrainz) (unchanged name).
    static let musicLookup = OptionTextEntry(
        title: "Look Up Music (MusicBrainz)",
        note: "Searches the MusicBrainz music database for this song or album and adds its tags and cover picture. Only the artist, title and album are sent. A song that is not a clear match is left as it is.",
        technical: "MusicBrainz lookup")

    /// Add Dolby Vision (one switch; the file decides which kind, D-549).
    static let addDolbyVision = OptionTextEntry(
        title: "Add Dolby Vision",
        note: "Adds Dolby Vision to the HDR video without re-encoding the picture. The kind depends on the file: HDR10+ or HDR10 becomes Dolby Vision 8.1, and HLG becomes Dolby Vision 8.4. Each file shows its own wording.",
        technical: "Dolby Vision profile 8.1 (from HDR10+ or HDR10) or 8.4 (from HLG) via dovi_tool")
    /// Remove Dolby Vision.
    static let removeDolbyVision = OptionTextEntry(
        title: "Remove Dolby Vision",
        note: "Takes the Dolby Vision data out and keeps the ordinary HDR or SDR picture underneath. The picture is not re-encoded.",
        technical: "Strip Dolby Vision RPU, keep the base layer")
    /// Change Dolby Vision 7 to 8.1.
    static let changeDolbyVision7 = OptionTextEntry(
        title: "Change Dolby Vision 7 to 8.1",
        note: "Dolby Vision 7 comes from discs and is not accepted by many players. This turns it into Dolby Vision 8.1, which most players accept. Extra detail in the second layer, if any, is not kept; you are asked first.",
        technical: "Dolby Vision profile 7 to profile 8.1 conversion (dovi_tool mode 2)")
    /// Add HDR10+ (measured from the picture).
    static let addHDR10Plus = OptionTextEntry(
        title: "Add HDR10+ (measured from the picture)",
        note: "Measures the brightness of each scene and adds HDR10+ scene-by-scene data, without re-encoding the picture. The result is made from the picture itself, not from a studio grade.",
        technical: "Generate HDR10+ dynamic metadata (hdr10plus_tool) and inject it")
    /// Remove HDR10+.
    static let removeHDR10Plus = OptionTextEntry(
        title: "Remove HDR10+",
        note: "Takes the HDR10+ scene-by-scene data out. The ordinary HDR10 picture stays.",
        technical: "Strip HDR10+ SEI metadata")

    /// DVD subtitles in MP4 (D-547).
    static let dvdSubtitles = OptionTextEntry(
        title: "DVD subtitles in MP4",
        note: "A DVD's subtitles are pictures. For MP4: Text only makes text subtitles by text recognition; Keep the pictures copies the original pictures in as they are; Both does both. A MOV cannot hold the pictures, so it always gets text subtitles, and the pictures are saved beside the film as .idx and .sub files. Colours and formatting are kept where possible. If the text cannot be made (for example the reader tools are missing), the disc is saved as MKV instead and the app says so.",
        technical: "DVD VobSub (dvd_subtitle) in MP4 as mp4s pictures, text by OCR, and in MOV as text plus .idx/.sub files")

    /// Every option's words with a short key, in the order the panels list them; tests walk this list.
    static let all: [(key: String, entry: OptionTextEntry)] = [
        ("renameVideo", renameVideo), ("renameAudio", renameAudio), ("renameSubtitles", renameSubtitles),
        ("keepSubtitles", keepSubtitles), ("cea608", cea608), ("cea708", cea708), ("aac", aac),
        ("audioChanges", audioChanges), ("alac", alac), ("flac", flac), ("iamf", iamf), ("iamfInMovie", iamfInMovie),
        ("replaceSources", replaceSources), ("trashSource", trashSource), ("package", package), ("lookup", lookup),
        ("catalogArtwork", catalogArtwork), ("trickplay", trickplay), ("musicLookup", musicLookup),
        ("addDolbyVision", addDolbyVision), ("removeDolbyVision", removeDolbyVision),
        ("changeDolbyVision7", changeDolbyVision7), ("addHDR10Plus", addHDR10Plus), ("removeHDR10Plus", removeHDR10Plus),
        ("dvdSubtitles", dvdSubtitles),
    ]
}
