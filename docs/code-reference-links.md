# Code reference links

Vetted links for explanatory comments in the code (owner's comment standard B1).

- **Use only these links in code comments.** Do not add a link from memory; a link that has not been checked may not exist.
- To add a link: open it, confirm it answers 200 and explains the thing, then add a line in the form `- <URL> - description (verified DATE)` under the right topic.
- Re-check everything with `python3 tools/verify_code_links.py` (exit 1 and a list of failures if any link is dead). Last full check: 2026-12-07.
- Apple developer pages are JavaScript pages: a 200 means the page address exists, and the page content loads in a browser.
- Community pages (marked) are used only where no official page exists.


## Python 3 standard library (modules imported in src/*.py, plus ast, argparse, typing)

- <https://docs.python.org/3/library/array.html> - array: compact typed arrays of numbers (verified 2026-12-07)
- <https://docs.python.org/3/library/base64.html> - base64: Base16/32/64 encoding and decoding (verified 2026-12-07)
- <https://docs.python.org/3/library/binascii.html> - binascii: conversions between binary and ASCII (verified 2026-12-07)
- <https://docs.python.org/3/library/bisect.html> - bisect: keep a sorted list sorted, binary search (verified 2026-12-07)
- <https://docs.python.org/3/library/bz2.html> - bz2: bzip2 compression (verified 2026-12-07)
- <https://docs.python.org/3/library/collections.html> - collections: deque, Counter, defaultdict, OrderedDict, namedtuple (verified 2026-12-07)
- <https://docs.python.org/3/library/concurrent.futures.html> - concurrent.futures: thread and process pool executors (verified 2026-12-07)
- <https://docs.python.org/3/library/contextlib.html> - contextlib: helpers for with-statement context managers (verified 2026-12-07)
- <https://docs.python.org/3/library/copy.html> - copy: shallow and deep copy (verified 2026-12-07)
- <https://docs.python.org/3/library/csv.html> - csv: reading and writing CSV files (verified 2026-12-07)
- <https://docs.python.org/3/library/ctypes.html> - ctypes: call C libraries from Python (verified 2026-12-07)
- <https://docs.python.org/3/library/dataclasses.html> - dataclasses: the @dataclass decorator (verified 2026-12-07)
- <https://docs.python.org/3/library/datetime.html> - datetime: dates, times and time zones (verified 2026-12-07)
- <https://docs.python.org/3/library/errno.html> - errno: standard error number symbols (verified 2026-12-07)
- <https://docs.python.org/3/library/faulthandler.html> - faulthandler: dump tracebacks on fatal errors (verified 2026-12-07)
- <https://docs.python.org/3/library/fcntl.html> - fcntl: file descriptor control and file locking (Unix) (verified 2026-12-07)
- <https://docs.python.org/3/library/filecmp.html> - filecmp: compare files and directories (verified 2026-12-07)
- <https://docs.python.org/3/library/fractions.html> - fractions: exact rational numbers (verified 2026-12-07)
- <https://docs.python.org/3/library/functools.html> - functools: lru_cache, partial, reduce, wraps (verified 2026-12-07)
- <https://docs.python.org/3/library/gzip.html> - gzip: gzip compression (verified 2026-12-07)
- <https://docs.python.org/3/library/hashlib.html> - hashlib: SHA-256, MD5 and other digests (verified 2026-12-07)
- <https://docs.python.org/3/library/html.html> - html: escaping and unescaping HTML text (verified 2026-12-07)
- <https://docs.python.org/3/library/io.html> - io: streams, BytesIO, StringIO (verified 2026-12-07)
- <https://docs.python.org/3/library/itertools.html> - itertools: iterator building blocks (verified 2026-12-07)
- <https://docs.python.org/3/library/json.html> - json: JSON encoding and decoding (verified 2026-12-07)
- <https://docs.python.org/3/library/logging.html> - logging: the standard logging facility (verified 2026-12-07)
- <https://docs.python.org/3/library/math.html> - math: mathematical functions (verified 2026-12-07)
- <https://docs.python.org/3/library/mmap.html> - mmap: memory-mapped files (verified 2026-12-07)
- <https://docs.python.org/3/library/os.html> - os: operating-system interfaces (verified 2026-12-07)
- <https://docs.python.org/3/library/pathlib.html> - pathlib: object-oriented file paths (verified 2026-12-07)
- <https://docs.python.org/3/library/plistlib.html> - plistlib: reading and writing Apple property lists (verified 2026-12-07)
- <https://docs.python.org/3/library/random.html> - random: pseudo-random numbers (verified 2026-12-07)
- <https://docs.python.org/3/library/re.html> - re: regular expression operations (verified 2026-12-07)
- <https://docs.python.org/3/library/secrets.html> - secrets: secure random values (verified 2026-12-07)
- <https://docs.python.org/3/library/shlex.html> - shlex: split and quote shell-style strings (verified 2026-12-07)
- <https://docs.python.org/3/library/shutil.html> - shutil: high-level file operations (verified 2026-12-07)
- <https://docs.python.org/3/library/signal.html> - signal: asynchronous event handlers (verified 2026-12-07)
- <https://docs.python.org/3/library/stat.html> - stat: interpreting os.stat results (verified 2026-12-07)
- <https://docs.python.org/3/library/statistics.html> - statistics: mean, median and other statistics (verified 2026-12-07)
- <https://docs.python.org/3/library/struct.html> - struct: pack and unpack binary data (used for MP4 boxes) (verified 2026-12-07)
- <https://docs.python.org/3/library/subprocess.html> - subprocess: run external programs such as ffmpeg and mkvmerge (verified 2026-12-07)
- <https://docs.python.org/3/library/sys.html> - sys: interpreter-specific parameters and functions (verified 2026-12-07)
- <https://docs.python.org/3/library/tempfile.html> - tempfile: temporary files and directories (verified 2026-12-07)
- <https://docs.python.org/3/library/threading.html> - threading: thread-based parallelism (verified 2026-12-07)
- <https://docs.python.org/3/library/time.html> - time: time access and conversions (verified 2026-12-07)
- <https://docs.python.org/3/library/traceback.html> - traceback: print or format stack traces (verified 2026-12-07)
- <https://docs.python.org/3/library/unicodedata.html> - unicodedata: Unicode character database (verified 2026-12-07)
- <https://docs.python.org/3/library/urllib.request.html> - urllib.request: open URLs (catalog lookups) (verified 2026-12-07)
- <https://docs.python.org/3/library/urllib.parse.html> - urllib.parse: build and split URLs (verified 2026-12-07)
- <https://docs.python.org/3/library/xml.etree.elementtree.html> - xml.etree.ElementTree: parse and build XML (verified 2026-12-07)
- <https://docs.python.org/3/library/zlib.html> - zlib: deflate compression (verified 2026-12-07)
- <https://docs.python.org/3/library/ast.html> - ast: abstract syntax trees (used by checks) (verified 2026-12-07)
- <https://docs.python.org/3/library/argparse.html> - argparse: command-line parsing (verified 2026-12-07)
- <https://docs.python.org/3/library/typing.html> - typing: type hints (verified 2026-12-07)
- <https://docs.python.org/3/library/unittest.html> - unittest: the standard test framework (verified 2026-12-07)
- <https://docs.python.org/3/library/unittest.mock.html> - unittest.mock: mock objects for tests (verified 2026-12-07)

## Python language and how-to pages

- <https://docs.python.org/3/reference/datamodel.html> - The data model: special (dunder) methods and how objects behave (verified 2026-12-07)
- <https://docs.python.org/3/reference/compound_stmts.html#with> - The with statement and context managers (verified 2026-12-07)
- <https://docs.python.org/3/reference/expressions.html#yield-expressions> - Yield expressions: how generators work (verified 2026-12-07)
- <https://docs.python.org/3/howto/regex.html> - Regular expression HOWTO (friendlier than the re reference) (verified 2026-12-07)
- <https://docs.python.org/3/howto/logging.html> - Logging HOWTO (verified 2026-12-07)
- <https://docs.python.org/3/tutorial/classes.html> - Tutorial: classes (verified 2026-12-07)
- <https://docs.python.org/3/library/stdtypes.html> - Built-in types: str, bytes, list, dict, set and their methods (verified 2026-12-07)
- <https://docs.python.org/3/library/xml.html> - XML processing modules and their security notes (verified 2026-12-07)

## Swift language guide

- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/> - The Swift Programming Language: table of contents (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/concurrency/> - async/await, Task, actors, MainActor (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/protocols/> - Protocols (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/closures/> - Closures (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/enumerations/> - Enumerations and associated values (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/errorhandling/> - Error handling: throw, try, catch (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/optionalchaining/> - Optional chaining (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/properties/> - Properties: stored, computed, observers, wrappers (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/extensions/> - Extensions (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/generics/> - Generics (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/classesandstructures/> - Structures and classes (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/attributes/> - Attributes such as @MainActor and @escaping (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/stringsandcharacters/> - Strings and characters (verified 2026-12-07)
- <https://docs.swift.org/swift-book/documentation/the-swift-programming-language/collectiontypes/> - Arrays, sets and dictionaries (verified 2026-12-07)

## SwiftUI

- <https://developer.apple.com/documentation/swiftui> - SwiftUI framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/view> - View protocol (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/app> - App protocol (program entry point) (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/scene> - Scene protocol (windows) (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/state> - @State property wrapper (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/binding> - @Binding property wrapper (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/observedobject> - @ObservedObject (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/stateobject> - @StateObject (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/environmentobject> - @EnvironmentObject (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/appstorage> - @AppStorage: values kept in UserDefaults (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/list> - List view (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/hsplitview> - HSplitView: side-by-side resizable panes (macOS) (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/nsviewrepresentable> - NSViewRepresentable: embed an AppKit view in SwiftUI (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/view/ondrop(of:istargeted:perform:)> - onDrop: accept dragged files and items (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/appkit-integration> - Using AppKit views and controllers in SwiftUI (verified 2026-12-07)
- <https://developer.apple.com/documentation/swiftui/managing-model-data-in-your-app> - Managing model data in a SwiftUI app (verified 2026-12-07)
- <https://developer.apple.com/documentation/combine/observableobject> - ObservableObject and @Published (Combine) (verified 2026-12-07)

## AppKit

- <https://developer.apple.com/documentation/appkit> - AppKit framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/appkit/nsopenpanel> - NSOpenPanel: choose files to open (verified 2026-12-07)
- <https://developer.apple.com/documentation/appkit/nssavepanel> - NSSavePanel: choose where to save (verified 2026-12-07)
- <https://developer.apple.com/documentation/appkit/nsalert> - NSAlert: modal alert dialogs (verified 2026-12-07)
- <https://developer.apple.com/documentation/appkit/nsworkspace> - NSWorkspace: open files, reveal in Finder, launch apps (verified 2026-12-07)
- <https://developer.apple.com/documentation/appkit/nstextview> - NSTextView: multi-line text (verified 2026-12-07)
- <https://developer.apple.com/documentation/appkit/nsimage> - NSImage (verified 2026-12-07)
- <https://developer.apple.com/documentation/appkit/nspasteboard> - NSPasteboard: copy and paste, drag data (verified 2026-12-07)
- <https://developer.apple.com/documentation/appkit/nsevent> - NSEvent: keyboard and mouse events (verified 2026-12-07)
- <https://developer.apple.com/documentation/applicationservices> - ApplicationServices framework (verified 2026-12-07)
- <https://developer.apple.com/documentation/coregraphics> - Core Graphics framework (verified 2026-12-07)

## Foundation, Swift standard types, Dispatch, UniformTypeIdentifiers

- <https://developer.apple.com/documentation/foundation> - Foundation framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/foundation/process> - Process: launch external programs (verified 2026-12-07)
- <https://developer.apple.com/documentation/foundation/pipe> - Pipe: connect process output and input (verified 2026-12-07)
- <https://developer.apple.com/documentation/foundation/filemanager> - FileManager: files and folders (verified 2026-12-07)
- <https://developer.apple.com/documentation/foundation/userdefaults> - UserDefaults: saved settings (verified 2026-12-07)
- <https://developer.apple.com/documentation/foundation/jsondecoder> - JSONDecoder (verified 2026-12-07)
- <https://developer.apple.com/documentation/foundation/urlsession> - URLSession: network requests (verified 2026-12-07)
- <https://developer.apple.com/documentation/foundation/nsapplescript> - NSAppleScript: run AppleScript from the app (verified 2026-12-07)
- <https://developer.apple.com/documentation/swift/codable> - Codable: Encodable and Decodable (verified 2026-12-07)
- <https://developer.apple.com/documentation/dispatch/dispatchqueue> - DispatchQueue: run work on queues (verified 2026-12-07)
- <https://developer.apple.com/documentation/uniformtypeidentifiers> - UniformTypeIdentifiers framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/uniformtypeidentifiers/uttype-swift.struct> - UTType: file type identifiers (verified 2026-12-07)

## AVFoundation, CoreMedia, ImageIO, Vision, UserNotifications, DiskArbitration

- <https://developer.apple.com/documentation/avfoundation> - AVFoundation framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/avfoundation/avasset> - AVAsset: a media file's tracks and metadata (verified 2026-12-07)
- <https://developer.apple.com/documentation/avfoundation/avplayer> - AVPlayer: playback (verified 2026-12-07)
- <https://developer.apple.com/documentation/avfoundation/avassetimagegenerator> - AVAssetImageGenerator: still frames from video (verified 2026-12-07)
- <https://developer.apple.com/documentation/avfoundation/avmetadataitem> - AVMetadataItem: one metadata value (verified 2026-12-07)
- <https://developer.apple.com/documentation/avfoundation/avmediacharacteristic> - AVMediaCharacteristic: media characteristics such as accessibility (verified 2026-12-07)
- <https://developer.apple.com/documentation/avfoundation/media-reading-and-writing> - Reading and writing media (verified 2026-12-07)
- <https://developer.apple.com/documentation/coremedia/cmtime> - CMTime: exact rational media times (verified 2026-12-07)
- <https://developer.apple.com/documentation/imageio> - Image I/O framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/imageio/cgimagesource> - CGImageSource: read images and thumbnails (verified 2026-12-07)
- <https://developer.apple.com/documentation/vision> - Vision framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/vision/vnrecognizetextrequest> - VNRecognizeTextRequest: text recognition (OCR) (verified 2026-12-07)
- <https://developer.apple.com/documentation/usernotifications> - UserNotifications framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/usernotifications/unusernotificationcenter> - UNUserNotificationCenter: show notifications (verified 2026-12-07)
- <https://developer.apple.com/documentation/diskarbitration> - DiskArbitration framework overview (disks and volumes) (verified 2026-12-07)

## OSLog, Security, CryptoKit

- <https://developer.apple.com/documentation/os/logger> - Logger: structured logging (verified 2026-12-07)
- <https://developer.apple.com/documentation/os/oslog> - OSLog framework (verified 2026-12-07)
- <https://developer.apple.com/documentation/os/logging> - Generating log messages from your code (verified 2026-12-07)
- <https://developer.apple.com/documentation/security> - Security framework overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/security/keychain-services> - Keychain Services (verified 2026-12-07)
- <https://developer.apple.com/documentation/security/secitemadd(_:_:)> - SecItemAdd: add a Keychain item (verified 2026-12-07)
- <https://developer.apple.com/documentation/security/secstaticcode> - SecStaticCode: inspect a code signature on disk (verified 2026-12-07)
- <https://developer.apple.com/documentation/cryptokit> - CryptoKit overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/cryptokit/sha256> - SHA256 digest (verified 2026-12-07)

## DocC and symbol documentation

- <https://developer.apple.com/documentation/docc> - DocC overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/xcode/writing-symbol-documentation-in-your-source-files> - Writing /// documentation comments (Markdown, Parameters, Returns, Throws) (verified 2026-12-07)
- <https://developer.apple.com/documentation/xcode/formatting-your-documentation-content> - DocC content formatting and directives (verified 2026-12-07)

## FFmpeg

- <https://ffmpeg.org/ffmpeg.html> - ffmpeg command-line tool: options, stream selection, mapping, copy mode (verified 2026-12-07)
- <https://ffmpeg.org/ffprobe.html> - ffprobe: inspect media files, JSON output (verified 2026-12-07)
- <https://ffmpeg.org/ffmpeg-formats.html> - Container formats and muxer/demuxer options (verified 2026-12-07)
- <https://ffmpeg.org/ffmpeg-codecs.html> - Codecs and encoder options (verified 2026-12-07)
- <https://ffmpeg.org/ffmpeg-filters.html> - Filters (verified 2026-12-07)
- <https://ffmpeg.org/ffmpeg-bitstream-filters.html> - Bitstream filters (verified 2026-12-07)
- <https://ffmpeg.org/ffmpeg-utils.html> - Utilities: time durations, option syntax (verified 2026-12-07)
- <https://ffmpeg.org/general.html> - Supported formats, codecs and external libraries (verified 2026-12-07)

## MKVToolNix and Matroska

- <https://mkvtoolnix.download/> - MKVToolNix home (verified 2026-12-07)
- <https://mkvtoolnix.download/doc/mkvmerge.html> - mkvmerge manual (verified 2026-12-07)
- <https://mkvtoolnix.download/doc/mkvpropedit.html> - mkvpropedit manual: edit properties in place (verified 2026-12-07)
- <https://mkvtoolnix.download/doc/mkvextract.html> - mkvextract manual (verified 2026-12-07)
- <https://mkvtoolnix.download/doc/mkvinfo.html> - mkvinfo manual (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc9559.html> - RFC 9559: the Matroska specification (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc8794.html> - RFC 8794: EBML, the binary format Matroska is built on (verified 2026-12-07)
- <https://www.matroska.org/technical/elements.html> - Matroska element list (verified 2026-12-07)
- <https://www.matroska.org/technical/tagging.html> - Matroska tagging (verified 2026-12-07)
- <https://www.matroska.org/technical/chapters.html> - Matroska chapters (verified 2026-12-07)
- <https://www.matroska.org/technical/attachments.html> - Matroska attachments (cover art, fonts) (verified 2026-12-07)

## MP4, ISO base media and QuickTime file format

- <https://developer.apple.com/documentation/quicktime-file-format> - QuickTime File Format specification: overview (verified 2026-12-07)
- <https://developer.apple.com/documentation/quicktime-file-format/movie_atoms> - Movie atoms (moov and children) (verified 2026-12-07)
- <https://developer.apple.com/documentation/quicktime-file-format/edit_atom> - Edit atom (edts) (verified 2026-12-07)
- <https://developer.apple.com/documentation/quicktime-file-format/edit_list_atom> - Edit list atom (elst): trims and offsets (verified 2026-12-07)
- <https://developer.apple.com/documentation/quicktime-file-format/chapter_lists> - Chapter lists (chapter tracks) (verified 2026-12-07)
- <https://developer.apple.com/documentation/quicktime-file-format/user_data_atoms> - User data atoms (udta) (verified 2026-12-07)
- <https://developer.apple.com/documentation/quicktime-file-format/metadata_item_keys_atom> - Metadata item keys atom (keys) (verified 2026-12-07)
- <https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom> - Sample table atom (stbl) (verified 2026-12-07)
- <https://developer.apple.com/library/archive/documentation/QuickTime/QTFF/QTFFPreface/qtffPreface.html> - QuickTime File Format specification (archived original) (verified 2026-12-07)
- <https://www.loc.gov/preservation/digital/formats/fdd/fdd000079.shtml> - Library of Congress: ISO base media file format (ISO/IEC 14496-12) description (verified 2026-12-07)
- <https://www.loc.gov/preservation/digital/formats/fdd/fdd000155.shtml> - Library of Congress: MPEG-4 file format, version 2 (ISO/IEC 14496-14) (verified 2026-12-07)
- <https://mp4ra.org/registered-types/boxes> - MP4 Registration Authority: registered box types (verified 2026-12-07)
- <https://atomicparsley.sourceforge.net/mpeg-4files.html> - iTunes-style metadata atoms (ilst, covr, nam ...) explained (community page) (verified 2026-12-07)
- <https://exiftool.org/TagNames/QuickTime.html> - ExifTool table of QuickTime and iTunes metadata tags (community reference) (verified 2026-12-07)

## Other formats and codecs (FLAC, subtitles, XML, JSON)

- <https://xiph.org/flac/format.html> - FLAC format specification (STREAMINFO and metadata blocks) (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc9639.html> - RFC 9639: FLAC (verified 2026-12-07)
- <https://www.w3.org/TR/webvtt1/> - WebVTT: Web Video Text Tracks (verified 2026-12-07)
- <https://www.w3.org/TR/ttml2/> - TTML2: Timed Text Markup Language (verified 2026-12-07)
- <https://www.w3.org/TR/xml/> - XML 1.0 (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc8259.html> - RFC 8259: JSON (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc3986.html> - RFC 3986: URI syntax (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc8785.html> - RFC 8785: JSON Canonicalization Scheme (JCS), used for the .meedyameta document digest (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc4648.html> - RFC 4648: Base16, Base32 and Base64 encodings (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc3629.html> - RFC 3629: UTF-8 (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc6838.html> - RFC 6838: media type specifications and registration (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc7515.html> - RFC 7515: JSON Web Signature (the `crit` header idea behind `mustUnderstand`) (verified 2026-12-07)
- <https://json-schema.org/draft/2020-12> - JSON Schema draft 2020-12 (verified 2026-12-07)
- <https://json-schema.org/draft/2020-12/json-schema-core> - JSON Schema 2020-12 core specification (verified 2026-12-07)
- <https://unicode.org/reports/tr15/> - Unicode Standard Annex #15: normalization forms (NFC) (verified 2026-12-07)
- <https://www.itu.int/rec/T-REC-H.265> - ITU-T H.265 (HEVC) recommendation page (verified 2026-12-07)

## MediaInfo

- <https://www.mediaarea.net/en/MediaInfo> - MediaInfo home (verified 2026-12-07)
- <https://mediaarea.net/en/MediaInfo/Support> - MediaInfo support and documentation links (verified 2026-12-07)
- <https://mediaarea.net/MediaInfo/Support/Formats> - Formats MediaInfo can read (verified 2026-12-07)

## Dolby, DTS and IAMF/Eclipsa audio

- <https://aomediacodec.github.io/iamf/> - AOMedia Immersive Audio Model and Formats (IAMF) specification (Eclipsa Audio is built on it) (verified 2026-12-07)
- <https://aomedia.org/specifications/iamf/> - AOMedia IAMF specification page (verified 2026-12-07)
- <https://www.dolby.com/technologies/dolby-atmos/> - Dolby Atmos overview (verified 2026-12-07)
- <https://www.dolby.com/technologies/dolby-vision/> - Dolby Vision overview (verified 2026-12-07)
- <https://professionalsupport.dolby.com/> - Dolby Professional Support (technical articles) (verified 2026-12-07)
- <https://dts.com/> - DTS home (verified 2026-12-07)

## Language codes: ISO 639, BCP 47, IANA

- <https://www.loc.gov/standards/iso639-2/php/code_list.php> - ISO 639-2 code list (Library of Congress registration authority) (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc5646.html> - RFC 5646 (BCP 47): tags for identifying languages (verified 2026-12-07)
- <https://www.rfc-editor.org/rfc/rfc4647.html> - RFC 4647 (BCP 47): matching of language tags (verified 2026-12-07)
- <https://www.iana.org/assignments/language-subtag-registry/language-subtag-registry> - IANA language subtag registry (verified 2026-12-07)
- <https://www.w3.org/International/articles/language-tags/> - W3C: choosing and using language tags (verified 2026-12-07)

## Catalog services the app calls

- <https://developer.themoviedb.org/docs/getting-started> - TMDB API: getting started (verified 2026-12-07)
- <https://developer.themoviedb.org/reference/intro/getting-started> - TMDB API reference: introduction (verified 2026-12-07)
- <https://developer.themoviedb.org/docs/search-and-query-for-details> - TMDB: search and query for details (verified 2026-12-07)
- <https://developer.themoviedb.org/docs/image-basics> - TMDB: image URLs and sizes (verified 2026-12-07)
- <https://developer.themoviedb.org/docs/rate-limiting> - TMDB: rate limiting (verified 2026-12-07)
- <https://thetvdb.github.io/v4-api/> - TheTVDB API v4 reference (verified 2026-12-07)
- <https://www.thetvdb.com/api-information> - TheTVDB API information and licensing (verified 2026-12-07)
- <https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/index.html> - iTunes Search API documentation (verified 2026-12-07)
- <https://developer.imdb.com/> - IMDb developer documentation (verified 2026-12-07)
- <https://musicbrainz.org/doc/MusicBrainz_API> - MusicBrainz web service (API) overview (verified 2026-12-07)
- <https://musicbrainz.org/doc/MusicBrainz_API/Rate_Limiting> - MusicBrainz: rate limiting and the required User-Agent (verified 2026-12-07)
- <https://musicbrainz.org/doc/MusicBrainz_API/Search> - MusicBrainz: search syntax and the fields of each index (verified 2026-12-07)
- <https://musicbrainz.org/doc/About/Data_License> - MusicBrainz data licences: core data CC0, supplementary data CC BY-NC-SA (verified 2026-12-07)
- <https://musicbrainz.org/doc/MusicBrainz_Database> - MusicBrainz database: what the entities are (verified 2026-12-07)
- <https://musicbrainz.org/doc/Cover_Art_Archive/API> - Cover Art Archive API (verified 2026-12-07)
- <https://coverartarchive.org/> - Cover Art Archive home page (verified 2026-12-07)
- <https://metabrainz.org/supporters/account-type> - MetaBrainz supporter tiers, including commercial use (verified 2026-12-07)
- <https://picard-docs.musicbrainz.org/en/latest/appendices/tag_mapping.html> - MusicBrainz Picard: tag names used in each file format (verified 2026-12-07)

## macOS signing, notarisation, Gatekeeper, DMG

- <https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution> - Notarizing macOS software before distribution (verified 2026-12-07)
- <https://developer.apple.com/documentation/security/customizing-the-notarization-workflow> - Customizing the notarization workflow (notarytool, stapler) (verified 2026-12-07)
- <https://developer.apple.com/documentation/security/resolving-common-notarization-issues> - Resolving common notarization issues (verified 2026-12-07)
- <https://developer.apple.com/documentation/security/hardened-runtime> - Hardened runtime (verified 2026-12-07)
- <https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution> - Packaging Mac software for distribution (verified 2026-12-07)
- <https://developer.apple.com/support/code-signing/> - Code signing support (verified 2026-12-07)
- <https://developer.apple.com/documentation/bundleresources/entitlements> - Entitlements (verified 2026-12-07)
- <https://support.apple.com/guide/security/gatekeeper-and-runtime-protection-sec5599b66df/web> - Apple Platform Security: Gatekeeper and runtime protection (verified 2026-12-07)
- <https://keith.github.io/xcode-man-pages/hdiutil.1.html> - hdiutil man page (disk images) (verified 2026-12-07)
- <https://keith.github.io/xcode-man-pages/codesign.1.html> - codesign man page (verified 2026-12-07)
- <https://keith.github.io/xcode-man-pages/notarytool.1.html> - notarytool man page (verified 2026-12-07)
- <https://keith.github.io/xcode-man-pages/stapler.1.html> - stapler man page (verified 2026-12-07)
- <https://keith.github.io/xcode-man-pages/spctl.8.html> - spctl man page (Gatekeeper assessment) (verified 2026-12-07)
- <https://ss64.com/mac/hdiutil.html> - hdiutil command reference (community) (verified 2026-12-07)
- <https://dmgbuild.readthedocs.io/en/latest/> - dmgbuild documentation (used by tools/dmg_settings.py) (verified 2026-12-07)

## Sparkle updates and semantic versioning

- <https://sparkle-project.org/documentation/> - Sparkle documentation (verified 2026-12-07)
- <https://sparkle-project.org/documentation/publishing/> - Sparkle: publishing an update (appcast) (verified 2026-12-07)
- <https://sparkle-project.org/documentation/programmatic-setup/> - Sparkle: programmatic setup (verified 2026-12-07)
- <https://semver.org/> - Semantic Versioning home (verified 2026-12-07)
- <https://semver.org/spec/v2.0.0.html> - Semantic Versioning 2.0.0 specification (verified 2026-12-07)

## zsh, git, make and C

- <https://zsh.sourceforge.io/Doc/Release/zsh_toc.html> - zsh manual: contents (verified 2026-12-07)
- <https://zsh.sourceforge.io/Doc/Release/Parameters.html> - zsh: parameters (verified 2026-12-07)
- <https://zsh.sourceforge.io/Doc/Release/Expansion.html> - zsh: expansion (globbing, substitution) (verified 2026-12-07)
- <https://zsh.sourceforge.io/Doc/Release/Shell-Builtin-Commands.html> - zsh: builtin commands (verified 2026-12-07)
- <https://zsh.sourceforge.io/Doc/Release/Options.html> - zsh: options (setopt) (verified 2026-12-07)
- <https://zsh.sourceforge.io/Doc/Release/Conditional-Expressions.html> - zsh: conditional expressions ([[ ... ]]) (verified 2026-12-07)
- <https://zsh.sourceforge.io/Doc/Release/Functions.html> - zsh: functions (verified 2026-12-07)
- <https://git-scm.com/docs/git-worktree> - git worktree (verified 2026-12-07)
- <https://git-scm.com/docs/git-merge> - git merge (verified 2026-12-07)
- <https://git-scm.com/docs/git-push> - git push (verified 2026-12-07)
- <https://www.gnu.org/software/make/> - GNU make (verified 2026-12-07)
- <https://en.cppreference.com/w/c> - C language and standard library reference (verified 2026-12-07)

## Topics with no official page found

- ISO/IEC 14496-12 and 14496-14 on iso.org: the ISO site refuses automated checks (HTTP 403), so no iso.org link is listed. The Library of Congress pages above describe the same standards.
- ISO 639 language code list on iso.org: also 403. The Library of Congress ISO 639-2 page is used instead (it is the official registration authority).
- Dolby developer portal (developer.dolby.com): did not answer, so it is not listed.
- DTS technical specifications: only the DTS home page was confirmed; the specifications are behind a licence.
- IMDb: only the developer home page was confirmed.
- ID3v2.4.0 frames on id3.org: the site answered HTTP 500 on 7 December 2026, so it is not listed.
