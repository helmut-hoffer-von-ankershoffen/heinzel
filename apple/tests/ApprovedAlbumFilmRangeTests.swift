import Foundation

/// Exercises the same range parser used by the workspace scheme handler.
@MainActor
func testApprovedAlbumFilmRanges() throws {
    func check(_ condition: Bool) throws {
        if !condition { throw NSError(domain: "ApprovedAlbumFilmRangeTests", code: 1) }
    }
    try check(AlbumLibrary.byteRange(nil, count: 100) == 0..<100)
    try check(AlbumLibrary.byteRange("bytes=10-19", count: 100) == 10..<20)
    try check(AlbumLibrary.byteRange("bytes=90-", count: 100) == 90..<100)
    try check(AlbumLibrary.byteRange("bytes=-10", count: 100) == 90..<100)
    try check(AlbumLibrary.byteRange("bytes=90-999", count: 100) == 90..<100)
    for value in ["bytes=100-", "bytes=2-1", "bytes=0-1,3-4", "bytes=-0", "bytes=+1-2", "path=/tmp/film"] {
        try check(AlbumLibrary.byteRange(value, count: 100) == nil)
    }

    let path = "/media/sha256/example.mp4"
    let source = URL(string: "https://latent-heinzels.heinzel.team" + path)!
    for host in ["latent-heinzels.com", "hard-felt.com"] {
        try check(AlbumHosts.admits(URL(string: "https://" + host + path), from: source))
    }
    for target in ["https://evil.example", "https://www.latent-heinzels.com", "https://www.hard-felt.com",
                   "http://latent-heinzels.com", "https://latent-heinzels.com:8443", "https://user@hard-felt.com",
                   "https://latent-heinzels.com.evil.example"] {
        try check(!AlbumHosts.admits(URL(string: target + path), from: source))
    }
    try check(!AlbumHosts.admits(URL(string: "https://latent-heinzels.com/other.mp4"), from: source))
    try check(!AlbumHosts.admits(URL(string: "https://latent-heinzels.com" + path + "?listener=1"), from: source))
    try check(!AlbumHosts.admits(URL(string: "https://latent-heinzels.com" + path),
                                 from: URL(string: "https://evil.example" + path)))
}
