// Fixed cases for the Metadata editor's mark rules (src/apple/MetadataMarks.swift). No window; nothing is written.
import Foundation

@main
struct MetadataMarksCheck {
    static var failures = 0

    static func check(_ name: String, _ got: String, _ want: String) {
        if got != want { failures += 1; print("FAIL \(name): got \(got.debugDescription), want \(want.debugDescription)") }
    }

    static func main() {
        let title = { (current: String, original: String, originalMark: String, old: String, new: String) -> String in
            MetadataMarks.title(current, original: original, originalMark: originalMark, from: old, to: new)
        }
        check("add", title("English", "English", "none", "none", "binaural"), "English (Binaural)")
        check("remove", title("English (Binaural)", "English", "none", "binaural", "none"), "English")
        check("swap", title("English (Binaural)", "English", "none", "binaural", "headphone"), "English (Headphone-processed)")
        check("not twice", title("Binaural mix", "Binaural mix", "none", "none", "binaural"), "Binaural mix")
        check("own word stays", title("Mix (Binaural)", "Mix (Binaural)", "none", "binaural", "none"), "Mix (Binaural)")
        check("file's mark removed", title("Mix (Binaural)", "Mix (Binaural)", "binaural", "binaural", "none"), "Mix")
        check("other title left", title("Concert", "Concert", "binaural", "binaural", "none"), "Concert")
        check("empty add", title("", "", "none", "none", "binaural"), "Binaural")
        check("empty remove", title("Binaural", "", "none", "binaural", "none"), "")
        check("never emptied", title("Binaural", "Binaural", "binaural", "binaural", "none"), "Binaural")
        check("downmix adds nothing", title("A", "A", "none", "none", "downmix"), "A")
        check("tick", MetadataMarks.toggled("sleepy,dark", "chill", on: true, order: ["dark", "chill"]), "dark,chill,sleepy")
        check("untick", MetadataMarks.toggled("dark,chill", "dark", on: false, order: ["dark", "chill"]), "chill")
        check("summary", MetadataMarks.summary(fieldCount: 2, marks: ["1": "binaural"]),
              "Track 2 marked binaural, 2 tag changes")
        check("summary names the cover", MetadataMarks.summary(fieldCount: 1, marks: [:], coverNote: "Cover picture removed"),
              "Cover picture removed, 1 tag change")
        check("empty summary", MetadataMarks.summary(fieldCount: 0, marks: [:]), "")
        if failures > 0 { exit(1) }
        print("OK")
    }
}
