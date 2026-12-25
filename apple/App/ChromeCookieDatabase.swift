#if os(macOS)
import Foundation
import SQLite3

/// Chrome's cookie database, read into this app's memory and written nowhere (ADR 0189).
///
/// The temporary folder is open to every program of the same person, and on macOS 27 Chrome's own folder is not: a copy
/// there, however short, would hand them every cookie's name and encrypted value. So there is none. The file and its
/// write-ahead log are read as they are, which neither locks nor changes them; a Chrome that is writing just then gets
/// one more try.
enum ChromeCookieDatabase {
    typealias Refusal = ChromeCookieImport.Refusal

    static let limit = 256 << 20
    /// How long a Chrome in the middle of a write has to finish it.
    static let pause: TimeInterval = 0.3
    private static let magic = Data("SQLite format 3\0".utf8)

    /// Do `work` on the profile's cookies as they are now; the memory they were read into is zeroed afterwards.
    static func with<Found>(profile folder: URL, _ work: (OpaquePointer) throws -> Found) throws -> Found {
        do {
            // Neither the file nor the folder it is in may be a link to somewhere else.
            let places = [folder.appending(path: "Network/Cookies"), folder.appending(path: "Cookies")]
            guard let file = try places.first(where: {
                try ChromeCookieImport.entry(at: $0.deletingLastPathComponent()).map { $0.st_mode & S_IFMT } == S_IFDIR
                    && ChromeCookieImport.entry(at: $0).map { $0.st_mode & S_IFMT } == S_IFREG
            }) else { throw Refusal.noDatabase }
            do { return try once(file, work) } catch Refusal.unreadableDatabase {
                Thread.sleep(forTimeInterval: pause)
                return try once(file, work)
            }
        } catch { throw ChromeCookieImport.refusal(error) }
    }

    private static func once<Found>(_ file: URL, _ work: (OpaquePointer) throws -> Found) throws -> Found {
        var image = try snapshot(of: file)
        defer { ChromeCookieImport.wipe(&image) }
        return try image.withUnsafeMutableBytes { bytes in
            var opened: OpaquePointer?
            defer { sqlite3_close(opened) }
            let size = Int64(bytes.count), kind = UInt32(SQLITE_DESERIALIZE_READONLY)
            guard sqlite3_open_v2(":memory:", &opened, SQLITE_OPEN_READWRITE, nil) == SQLITE_OK, let database = opened,
                  sqlite3_exec(database, "PRAGMA temp_store=MEMORY", nil, nil, nil) == SQLITE_OK,
                  sqlite3_deserialize(database, "main", bytes.bindMemory(to: UInt8.self).baseAddress, size, size, kind) == SQLITE_OK
            else { throw Refusal.unreadableDatabase }
            return try work(database)
        }
    }

    /// The database with what its write-ahead log adds, as one image. Refused while Chrome is in the middle of a write: a
    /// journal that is still needed, or a file that changed while it was read.
    private static func snapshot(of file: URL) throws -> Data {
        let before = try stamp(file)
        guard try !unfinished(file), var image = try contents(of: file, limit: limit) else { throw Refusal.unreadableDatabase }
        var log = try contents(of: URL(filePath: file.path + "-wal"), limit: limit) ?? Data()
        defer { ChromeCookieImport.wipe(&log) }
        guard try stamp(file) == before, try !unfinished(file) else {
            ChromeCookieImport.wipe(&image)
            throw Refusal.unreadableDatabase
        }
        apply(log, to: &image)
        guard image.count >= 100, image.starts(with: magic) else { throw Refusal.unreadableDatabase }
        // Its log is in it now; SQLite opens no image that says it has one beside it.
        if image[18] == 2 { image[18] = 1 }
        if image[19] == 2 { image[19] = 1 }
        return image
    }

    /// Which state of the file this is: every write changes one of these.
    private static func stamp(_ file: URL) throws -> [Int] {
        guard let now = try ChromeCookieImport.entry(at: file) else { throw Refusal.unreadableDatabase }
        return [Int(now.st_ino), Int(now.st_size), now.st_mtimespec.tv_sec, now.st_mtimespec.tv_nsec]
    }

    /// Whether the file has a rollback journal that is still needed: a write goes on, or was cut off.
    private static func unfinished(_ file: URL) throws -> Bool {
        let begin = Data([0xd9, 0xd5, 0x05, 0xf9, 0x20, 0xa1, 0x63, 0xd7])
        return try contents(of: URL(filePath: file.path + "-journal"), limit: limit, first: 8) == begin
    }

    /// A regular file's bytes, or its `first` ones; a link is not followed. Nil for no file.
    static func contents(of file: URL, limit: Int, first: Int? = nil) throws -> Data? {
        let descriptor = open(file.path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)
        guard descriptor >= 0 else {
            if errno == ENOENT || errno == ENOTDIR { return nil }
            throw errno == EPERM || errno == EACCES ? Refusal.blocked : Refusal.unreadableDatabase
        }
        let handle = FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
        var found = stat()
        guard fstat(descriptor, &found) == 0, found.st_mode & S_IFMT == S_IFREG, found.st_size <= limit else {
            throw Refusal.unreadableDatabase
        }
        do { return try handle.read(upToCount: first ?? Int(found.st_size)) ?? Data() } catch { throw ChromeCookieImport.refusal(error) }
    }

    /// Lay the log's committed pages over the file's own, as SQLite reads the two together: frames count up to the last
    /// commit whose checksums hold, and what follows is left out.
    static func apply(_ log: Data, to image: inout Data) {
        log.withUnsafeBytes { bytes in
            func word(_ at: Int) -> UInt32 { UInt32(bigEndian: bytes.loadUnaligned(fromByteOffset: at, as: UInt32.self)) }
            guard bytes.count >= 32, word(0) & ~1 == 0x377f_0682, word(4) == 3_007_000 else { return }
            let bigEndian = word(0) & 1 == 1, page = Int(word(8))
            guard (512...65_536).contains(page), page & (page - 1) == 0 else { return }
            var sum = (UInt32(0), UInt32(0))
            func add(_ from: Int, _ count: Int) {
                for at in stride(from: from, to: from + count, by: 8) {
                    let first = bytes.loadUnaligned(fromByteOffset: at, as: UInt32.self)
                    let second = bytes.loadUnaligned(fromByteOffset: at + 4, as: UInt32.self)
                    sum.0 &+= (bigEndian ? first.bigEndian : first.littleEndian) &+ sum.1
                    sum.1 &+= (bigEndian ? second.bigEndian : second.littleEndian) &+ sum.0
                }
            }
            add(0, 24)
            guard sum == (word(24), word(28)) else { return }
            var written: [Int: Int] = [:], committed: [Int: Int] = [:], size = 0
            var frame = 32
            while frame + 24 + page <= bytes.count, word(frame + 8) == word(16), word(frame + 12) == word(20) {
                add(frame, 8)
                add(frame + 24, page)
                let number = Int(word(frame))
                guard sum == (word(frame + 16), word(frame + 20)), number > 0 else { break }
                written[number] = frame + 24
                if word(frame + 4) > 0 {
                    size = Int(word(frame + 4))
                    committed = written
                }
                frame += 24 + page
            }
            guard size > 0, size * page <= limit else { return }
            if image.count > size * page { image.removeSubrange((size * page)...) }
            image.append(Data(count: size * page - image.count))
            for (number, from) in committed where number <= size {
                image.replaceSubrange((number - 1) * page..<number * page, with: UnsafeRawBufferPointer(rebasing: bytes[from..<from + page]))
            }
        }
    }

    // MARK: rows

    enum Cell {
        case integer(Int64), text(String), blob(Data), null
        var integer: Int64? { if case let .integer(value) = self { value } else { nil } }
        var text: String? { if case let .text(value) = self { value } else { nil } }
        var blob: Data? { if case let .blob(value) = self { value } else { nil } }
    }

    static func query(_ database: OpaquePointer, _ sql: String) throws -> [[Cell]] {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK else {
            throw Refusal.unreadableDatabase
        }
        defer { sqlite3_finalize(statement) }
        var rows: [[Cell]] = []
        while true {
            let step = sqlite3_step(statement)
            if step == SQLITE_DONE { return rows }
            guard step == SQLITE_ROW else { throw Refusal.unreadableDatabase }
            rows.append((0..<sqlite3_column_count(statement)).map { index in
                switch sqlite3_column_type(statement, index) {
                case SQLITE_INTEGER: return .integer(sqlite3_column_int64(statement, index))
                case SQLITE_TEXT: return .text(String(cString: sqlite3_column_text(statement, index)))
                case SQLITE_BLOB:
                    let count = Int(sqlite3_column_bytes(statement, index))
                    guard count > 0, let bytes = sqlite3_column_blob(statement, index) else { return .blob(Data()) }
                    return .blob(Data(bytes: bytes, count: count))
                default: return .null
                }
            })
        }
    }

    // MARK: what an older app left

    /// Remove the copies an app up to 0.9.99rc70 made for a read and left when it ended in the middle of one. Only a folder
    /// of this person whose name is exactly the one that app gave: nothing else of the temporary folder is touched.
    static func removeOldCopies(in folder: URL = FileManager.default.temporaryDirectory) {
        let prefix = "chrome-cookies-"
        let names = (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []
        for name in names where name.hasPrefix(prefix) {
            let given = String(name.dropFirst(prefix.count)), place = folder.appending(path: name)
            var found = stat()
            guard UUID(uuidString: given)?.uuidString == given, lstat(place.path, &found) == 0,
                  found.st_mode & S_IFMT == S_IFDIR, found.st_uid == getuid() else { continue }
            try? FileManager.default.removeItem(at: place)
        }
    }
}
#endif
