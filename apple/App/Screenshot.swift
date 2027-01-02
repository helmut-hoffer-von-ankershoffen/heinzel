import Foundation
import UniformTypeIdentifiers

/// What a chat's "Screenshot" gets (ADR 0233). The picture goes to the page that asked and nowhere else.
enum ScreenshotAnswer: Equatable, Sendable {
    case taken(Data, UTType), givenUp, notAllowed, failed

    var page: [String: String] {
        switch self {
        case .taken(let picture, let type):
            ["state": "taken", "picture": picture.base64EncodedString(), "type": type.preferredMIMEType ?? "image/png"]
        case .givenUp: ["state": "given-up"]
        case .notAllowed: ["state": "not-allowed"]
        case .failed: ["state": "failed"]
        }
    }
}

#if os(macOS)
import AppKit
import ScreenCaptureKit

/// The Mac's own `screencapture`: drag over an area, Space for a window, Escape gives up. macOS counts it as this app,
/// so it needs the app's right to the screen; a window from the system's own picker needs none.
struct AreaScreenshot: Sendable {
    var tool = URL(filePath: "/usr/sbin/screencapture")
    var allowed: @Sendable () -> Bool = { CGPreflightScreenCaptureAccess() }
    /// macOS asks the person once; afterwards it only answers.
    var ask: @Sendable () -> Void = { _ = CGRequestScreenCaptureAccess() }
    var room = Self.room

    /// The tool writes to a file only: a pipe in its place would be replaced by one. It lies here, for this user alone, until it is read a moment later.
    static let room = FileManager.default.temporaryDirectory.appending(path: "HeinzelScreenshot", directoryHint: .isDirectory)

    /// At start: what a crash in that moment left behind.
    static func clear(_ room: URL = Self.room) { try? FileManager.default.removeItem(at: room) }

    func take() async -> ScreenshotAnswer {
        guard allowed() else {
            ask()
            return .notAllowed
        }
        let place = room.appending(path: UUID().uuidString, directoryHint: .isDirectory)
        defer { try? FileManager.default.removeItem(at: place) }
        do {
            try FileManager.default.createDirectory(at: place, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            let file = place.appending(path: "screenshot.png")
            try await run(["-i", "-t", "png", file.path])
            // Escape leaves no file, and the tool says nothing else about it.
            guard FileManager.default.fileExists(atPath: file.path) else { return .givenUp }
            let picture = try Data(contentsOf: file)
            return picture.isEmpty ? .failed : .taken(picture, .png)
        } catch {
            return .failed
        }
    }

    private func run(_ arguments: [String]) async throws {
        let process = Process()
        process.executableURL = tool
        process.arguments = arguments
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, any Error>) in
            process.terminationHandler = { _ in done.resume() }
            do { try process.run() } catch {
                process.terminationHandler = nil
                done.resume(throwing: error)
            }
        }
    }
}

/// One window from the system's own picker. The choice is the permission, and the picture never leaves memory.
@MainActor
final class WindowScreenshot: NSObject, SCContentSharingPickerObserver {
    private var pending: CheckedContinuation<ScreenshotAnswer, Never>?
    private let picker = SCContentSharingPicker.shared

    func take() async -> ScreenshotAnswer {
        // The system picker broadcasts to all observers. Never join another chat's or the audio picker’s choice.
        guard !picker.isActive else { return .failed }
        return await withCheckedContinuation { done in
            pending = done
            var modes = SCContentSharingPickerConfiguration()
            modes.allowedPickerModes = .singleWindow
            picker.defaultConfiguration = modes
            picker.add(self)
            picker.isActive = true
            picker.present(using: .window)
        }
    }

    private func finish(_ answer: ScreenshotAnswer) {
        guard let done = pending else { return }
        pending = nil
        picker.remove(self)
        picker.isActive = false // its sign in the menu bar goes
        done.resume(returning: answer)
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        Task { @MainActor in finish(.givenUp) }
    }

    nonisolated func contentSharingPickerStartDidFailWithError(_ error: any Error) {
        Task { @MainActor in finish(.failed) }
    }

    nonisolated func contentSharingPicker(
        _ picker: SCContentSharingPicker, didUpdateWith filter: SCContentFilter, for stream: SCStream?
    ) {
        // The picker hands it over for good; nobody else changes it.
        nonisolated(unsafe) let filter = filter
        Task { @MainActor in
            let shape = SCStreamConfiguration()
            shape.width = Int(filter.contentRect.width * CGFloat(filter.pointPixelScale))
            shape.height = Int(filter.contentRect.height * CGFloat(filter.pointPixelScale))
            shape.showsCursor = false
            let image = try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: shape)
            finish(image.flatMap(Self.png).map { .taken($0, .png) } ?? .failed)
        }
    }

    static func png(_ image: CGImage) -> Data? {
        let data = NSMutableData()
        guard let target = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(target, image, nil)
        return CGImageDestinationFinalize(target) ? data as Data : nil
    }
}
#else
import PhotosUI
import UIKit

/// The screenshots of this iPhone or iPad in Apple's own picker, the newest in sight. It runs outside the app: Heinzel
/// sees only the one that is tapped and needs no access to the photo library.
@MainActor
final class ChosenScreenshot: NSObject, PHPickerViewControllerDelegate, UIAdaptivePresentationControllerDelegate {
    private var pending: CheckedContinuation<NSItemProvider?, Never>?

    static var choice: PHPickerConfiguration {
        var choice = PHPickerConfiguration()
        choice.filter = .screenshots
        choice.selectionLimit = 1
        choice.preferredAssetRepresentationMode = .compatible
        return choice
    }

    func take(over presenter: UIViewController) async -> ScreenshotAnswer {
        let picker = PHPickerViewController(configuration: Self.choice)
        picker.delegate = self
        picker.sheetPresentationController?.detents = [.medium(), .large()]
        let chosen = await withCheckedContinuation { done in
            pending = done
            presenter.present(picker, animated: true)
            picker.presentationController?.delegate = self
        }
        guard let chosen else { return .givenUp }
        return await Self.read(chosen)
    }

    static func read(_ provider: NSItemProvider) async -> ScreenshotAnswer {
        guard let type = provider.registeredTypeIdentifiers.compactMap({ UTType($0) }).first(where: { $0.conforms(to: .image) })
        else { return .failed }
        return await withCheckedContinuation { done in
            _ = provider.loadDataRepresentation(for: type) { data, _ in
                done.resume(returning: data.map { .taken($0, type) } ?? .failed)
            }
        }
    }

    private func finish(_ chosen: NSItemProvider?) {
        nonisolated(unsafe) let chosen = chosen // Apple's picker hands it over for good
        pending?.resume(returning: chosen)
        pending = nil
    }

    func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
        picker.dismiss(animated: true)
        finish(results.first?.itemProvider)
    }

    func presentationControllerDidDismiss(_ presentationController: UIPresentationController) { finish(nil) }
}
#endif
