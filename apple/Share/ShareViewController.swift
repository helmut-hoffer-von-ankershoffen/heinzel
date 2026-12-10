import SwiftUI
import UniformTypeIdentifiers
#if os(iOS)
import UIKit
typealias PlatformViewController = UIViewController
typealias PlatformHostingController = UIHostingController
#else
import AppKit
typealias PlatformViewController = NSViewController
typealias PlatformHostingController = NSHostingController
#endif

/// Send to Heinzel in the share sheet and the Mac Share menu (ADR 0183): one link or text, one Heinzel, one note.
final class ShareViewController: PlatformViewController {
    private let model = ShareModel()

    #if os(macOS)
    override func loadView() { view = NSView(frame: NSRect(x: 0, y: 0, width: 420, height: 420)) }
    #endif

    override func viewDidLoad() {
        super.viewDidLoad()
        model.close = { [weak self] in self?.extensionContext?.completeRequest(returningItems: nil) }
        let host = PlatformHostingController(rootView: ShareView(model: model))
        addChild(host)
        host.view.frame = view.bounds
        #if os(iOS)
        host.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(host.view)
        host.didMove(toParent: self)
        #else
        host.view.autoresizingMask = [.width, .height]
        view.addSubview(host.view)
        #endif
        let items = (extensionContext?.inputItems as? [NSExtensionItem]) ?? []
        Task { await model.load(items) }
    }
}

@MainActor @Observable
final class ShareModel {
    enum Phase: Equatable { case loading, composing, sending, sent(String), saved, refused(String) }

    var phase = Phase.loading
    var heinzels: [WidgetHeinzel] = []
    var heinzel = ""
    var note = ""
    private(set) var item: SharedItem?
    @ObservationIgnored var close: () -> Void = {}
    @ObservationIgnored private let outbox = ShareOutbox.shared
    @ObservationIgnored private var destination: ShareDestination?

    var canSend: Bool {
        phase == .composing && item != nil && heinzels.contains { $0.id == heinzel }
            && note.unicodeScalars.count <= ShareManifest.maxNote
    }

    func load(_ items: [NSExtensionItem]) async {
        var url: URL?, text: String?
        for provider in items.flatMap({ $0.attachments ?? [] }) {
            if url == nil, provider.hasItemConformingToTypeIdentifier(UTType.url.identifier) {
                url = await Self.value(provider, UTType.url) { $0 as? URL ?? ($0 as? Data).flatMap { URL(dataRepresentation: $0, relativeTo: nil) } }
            } else if text == nil, provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
                text = await Self.value(provider, UTType.plainText) { $0 as? String ?? ($0 as? Data).flatMap { String(data: $0, encoding: .utf8) } }
            }
        }
        let content = items.first?.attributedContentText?.string
        item = SharedItem.of(url: url, title: items.first?.attributedTitle?.string ?? (url == nil ? nil : content),
                             text: url == nil ? text ?? content : text)
        guard item != nil else { phase = .refused(SharedItem.filesRefused); return }
        destination = outbox?.destination
        let snapshot = ActivityWidgetData.read()
        guard let destination, let snapshot, snapshot.workspaceScope == destination.catalog else {
            phase = .refused("Open Heinzel once and choose your workspace, then share again.")
            return
        }
        let listed = ActivityWidgetData.search(scope: destination.catalog, generation: snapshot.generation)
            .map(\.widgetHeinzel)
        let recent = outbox?.recent(catalog: destination.catalog)
        heinzels = ShareOutbox.ordered((listed.isEmpty ? snapshot.roster : listed).filter { $0.state != "retired" },
                                       recent: recent, id: \.id)
        heinzel = heinzels.first?.id ?? ""
        phase = heinzels.isEmpty ? .refused("There is no Heinzel to send to yet.") : .composing
    }

    private static func value<T: Sendable>(
        _ provider: NSItemProvider, _ type: UTType, _ read: @escaping @Sendable (Any) -> T?
    ) async -> T? {
        await withCheckedContinuation { done in
            provider.loadItem(forTypeIdentifier: type.identifier, options: nil) { value, _ in
                done.resume(returning: value.flatMap { read($0) })
            }
        }
    }

    func send() async {
        guard canSend, let item, let destination, let outbox,
              let name = heinzels.first(where: { $0.id == heinzel })?.name else { return }
        let id = UUID().uuidString
        guard let body = ShareManifest.body(requestID: id, heinzel: heinzel, item: item, note: note) else {
            phase = .refused("This item is too large to send.")
            return
        }
        phase = .sending
        let entry = ShareEntry(requestID: id, origin: destination.origin, workspace: destination.workspace,
                               heinzelName: name, body: body, created: .now)
        // Kept before the first attempt, so closing the sheet or losing the network loses nothing.
        guard outbox.save(entry) else {
            phase = .refused("Not saved: open Heinzel to send what already waits, then share again.")
            return
        }
        outbox.remember(heinzel, catalog: destination.catalog)
        var outcome = ShareOutcome.saved
        if let origin = URL(string: destination.origin),
           let signer = DeviceActionSigner.ready(workspace: destination.workspace),
           let client = DeviceActionClient(origin: origin, signer: signer) {
            outcome = await client.share(entry)
        }
        switch outcome {
        case .sent:
            outbox.remove(entry)
            phase = .sent(name)
        case .refused(let words):
            outbox.remove(entry)
            phase = .refused(words)
        case .saved:
            phase = .saved
        }
    }
}

struct ShareView: View {
    @Bindable var model: ShareModel

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Button(model.phase == .composing || model.phase == .loading ? "Cancel" : "Done") { model.close() }
                Spacer()
                Text("Send to Heinzel").font(.headline)
                Spacer()
                Button("Send") { Task { await model.send() } }.disabled(!model.canSend)
                    .keyboardShortcut(.defaultAction)
            }
            if let item = model.item {
                Text(item.words).lineLimit(4).font(.callout).foregroundStyle(.secondary)
            }
            switch model.phase {
            case .loading: ProgressView()
            case .composing:
                Picker("Heinzel", selection: $model.heinzel) {
                    ForEach(model.heinzels) { Text($0.name).tag($0.id) }
                }
                TextField("Note (optional)", text: $model.note, axis: .vertical)
                    .lineLimit(2...5).textFieldStyle(.roundedBorder)
                if model.note.unicodeScalars.count > ShareManifest.maxNote {
                    Text("A note has at most 1,000 characters.").font(.caption).foregroundStyle(.red)
                }
                Text("Links and text only. Files, PDFs and images can't be sent yet.")
                    .font(.caption).foregroundStyle(.secondary)
            case .sending: ProgressView("Sending…")
            case .sent(let name): Label("Sent to \(name)", systemImage: "checkmark.circle.fill")
            case .saved: Label("Saved. Heinzel sends it when you next open the app.", systemImage: "tray.and.arrow.down")
            case .refused(let words): Label(words, systemImage: "exclamationmark.triangle.fill")
            }
            Spacer(minLength: 0)
        }
        .padding()
        .privacySensitive()
    }
}
