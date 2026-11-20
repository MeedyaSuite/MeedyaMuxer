import Foundation
import Vision
import ImageIO

let args = CommandLine.arguments
let directory = URL(fileURLWithPath: args[1], isDirectory: true)
let images = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
    .filter { $0.pathExtension == "png" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
if #available(macOS 13.0, *) {
    request.automaticallyDetectsLanguage = true
}
request.usesLanguageCorrection = true
for image in images {
    autoreleasepool {
        let handler = VNImageRequestHandler(url: image, options: [:])
        var lines: [[String: Any]] = []
        var failure: String? = nil
        do {
            try handler.perform([request])
            for observation in request.results ?? [] {
                guard let candidate = observation.topCandidates(1).first else { continue }
                let b = observation.boundingBox
                lines.append(["text":candidate.string, "confidence":candidate.confidence,
                              "x":b.minX, "y":1-b.maxY, "w":b.width, "h":b.height])
            }
        } catch { failure = error.localizedDescription }
        var result: [String: Any] = ["file":image.lastPathComponent,"lines":lines]
        if let failure { result["error"] = failure }
        var json = try! JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
        json.append(10)
        FileHandle.standardOutput.write(json)
    }
}
