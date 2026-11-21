import Foundation

guard CommandLine.arguments.count == 2 else {
    exit(2)
}
do {
    var trashed: NSURL?
    try FileManager.default.trashItem(
        at: URL(fileURLWithPath: CommandLine.arguments[1]),
        resultingItemURL: &trashed
    )
    guard let path = trashed?.path else {
        throw CocoaError(.fileNoSuchFile)
    }
    print(path)
} catch {
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    exit(1)
}
