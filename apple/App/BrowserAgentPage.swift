#if os(macOS)
import AppKit
import WebKit

/// What an agent gets of one page: its elements, its text, a picture, and scrolling (ADR 0162).
///
/// The scripts are the fixed texts of this file; what an agent sends goes in as arguments, never into the text. They run in
/// a world of their own (`WKContentWorld`), so a script of the page can neither see them nor replace what they use.
/// What a password, one-time-code or card field holds never leaves the page: the reader leaves the value out, and a
/// picture has a grey box in its place. Frames of other documents are not read, and a picture has a grey box over them.
/// No script finds a field or a frame in a closed shadow root: a picture shows it (ADR 0162).
/// New after 0.9.98 (see `BrowserAgentCommands`).
@MainActor
struct BrowserAgentPage {
    static let world = WKContentWorld.world(name: "heinzel-browser-agent")
    /// The longest edge of a picture, as hz and the desktop app have it.
    static let longestEdge = 1568.0
    /// How long a page may take for one question; one stuck in a script of its own never answers.
    static var patience: Duration = .seconds(15)
    /// The last ref given out in any tab: a ref of an earlier document never names a part of a later one.
    private static var lastRef = 0

    let view: WKWebView
    let document: Int

    func read(interactive: Bool, root: Int?, limit: Int) async throws(BrowserAgentError) -> [String: Any] {
        let answer = try await ask(Self.readBody, [
            "interactive": interactive, "root": root ?? NSNull(), "limit": limit, "number": document, "last": Self.lastRef,
        ])
        Self.lastRef = max(Self.lastRef, answer["last"] as? Int ?? 0)
        return try Self.content(answer)
    }

    func text(limit: Int) async throws(BrowserAgentError) -> [String: Any] {
        try Self.content(try await ask(Self.textBody, ["limit": limit]))
    }

    func scroll(_ direction: String, steps: Int, ref: Int?, at point: (x: Int, y: Int)?) async throws(BrowserAgentError) {
        let answer = try await ask(Self.scrollBody, [
            "direction": direction, "step": steps * 100, "root": ref ?? NSNull(), "number": document,
            "x": point?.x ?? NSNull(), "y": point?.y ?? NSNull(),
        ])
        if answer["stale"] as? Bool == true { throw BrowserAgentCommands.Refusal.stale }
    }

    private static func content(_ answer: [String: Any]) throws(BrowserAgentError) -> [String: Any] {
        if answer["stale"] as? Bool == true { throw BrowserAgentCommands.Refusal.stale }
        guard let content = answer["content"] as? String, let truncated = answer["truncated"] as? Bool else {
            throw BrowserAgentCommands.Refusal.failed
        }
        return ["content": content, "truncated": truncated]
    }

    // MARK: a picture

    func screenshot(scale: Double) async throws(BrowserAgentError) -> (width: Int, height: Int, png: Data) {
        let before = try await secrets()
        let view = view
        let taken: Shot? = try await Self.within(Self.patience) { done in
            view.takeSnapshot(with: nil) { image, _ in
                done(image?.cgImage(forProposedRect: nil, context: nil, hints: nil).map { Shot(image: $0) })
            }
        }
        // Asked again afterwards: a page may have moved a field while the picture was taken.
        let hidden = before + (try await secrets())
        let size = view.bounds.size
        guard let taken, size.width >= 1, size.height >= 1 else { throw Self.uncaptured }
        let factor = min(scale, Self.longestEdge / max(size.width, size.height))
        let width = max(1, Int((size.width * factor).rounded())), height = max(1, Int((size.height * factor).rounded()))
        guard let canvas = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                     space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                     bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { throw Self.uncaptured }
        canvas.interpolationQuality = .high
        canvas.draw(taken.image, in: CGRect(x: 0, y: 0, width: width, height: height))
        canvas.setFillColor(CGColor(gray: 0.5, alpha: 1))
        for box in hidden {
            canvas.fill(CGRect(x: box.minX * factor, y: Double(height) - box.maxY * factor,
                               width: box.width * factor, height: box.height * factor).integral)
        }
        guard let image = canvas.makeImage(),
              let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else { throw Self.uncaptured }
        return (width, height, png)
    }

    private struct Shot: @unchecked Sendable { let image: CGImage }
    private static let uncaptured = BrowserAgentError(code: "failed", message: "The page could not be captured.")

    /// Where the page shows a value nobody but the person may see, in points of the view.
    private func secrets() async throws(BrowserAgentError) -> [CGRect] {
        guard let boxes = try await ask(Self.secretsBody, [:])["boxes"] as? [[Double]] else {
            throw BrowserAgentCommands.Refusal.failed
        }
        let zoom = view.pageZoom * view.magnification
        return boxes.filter { $0.count == 4 }.map {
            CGRect(x: $0[0] * zoom, y: $0[1] * zoom, width: $0[2] * zoom, height: $0[3] * zoom)
        }
    }

    // MARK: asking a page

    private struct Answer: @unchecked Sendable { let fields: [String: Any]? }

    private func ask(_ body: String, _ arguments: [String: Any]) async throws(BrowserAgentError) -> [String: Any] {
        let view = view
        let answer: Answer = try await Self.within(Self.patience) { done in
            view.callAsyncJavaScript(Self.library + body, arguments: arguments, in: nil, in: Self.world) { result in
                done(Answer(fields: (try? result.get()) as? [String: Any]))
            }
        }
        guard let fields = answer.fields else { throw BrowserAgentCommands.Refusal.failed }
        return fields
    }

    /// What `work` answers within `limit`; a later answer is dropped.
    private static func within<T: Sendable>(
        _ limit: Duration, _ work: (@escaping @MainActor (T) -> Void) -> Void
    ) async throws(BrowserAgentError) -> T {
        let answer: T? = await withCheckedContinuation { continuation in
            var waiting: CheckedContinuation<T?, Never>? = continuation
            let late = Task {
                do { try await Task.sleep(for: limit) } catch { return }
                waiting?.resume(returning: nil)
                waiting = nil
            }
            work { value in
                late.cancel()
                waiting?.resume(returning: value)
                waiting = nil
            }
        }
        guard let answer else { throw BrowserAgentCommands.Refusal.silent }
        return answer
    }

    // MARK: the scripts

    /// Fields, their secrets and their names; the rules for secrets are those of `browser-agent.js` (`DESCRIBE`,
    /// `neverField`).
    private static let library = #"""
    const cut = (value, limit = 200) => String(value == null ? "" : value).replace(/\s+/g, " ").trim().slice(0, limit);
    const inputType = (el) => el.localName === "input" ? cut(el.type).toLowerCase() : "";
    const PRESSED = ["button", "submit", "reset", "image", "checkbox", "radio", "file", "range", "color", "hidden"];
    const editable = (el) => (el.localName === "input" && !PRESSED.includes(inputType(el))) || el.localName === "textarea" ||
        el.localName === "select" || el.isContentEditable === true || cut(el.getAttribute("role")) === "textbox";
    const PASSWORD = /passw|kennwort|passcode|(?:^|[^a-z])pin(?:[^a-z]|$)/i;
    const CODE = /(?:^|[^a-z])(?:otp|totp|mfa|2fa|tan)(?:[^a-z]|$)|one[-_ ]?time|verification[-_ ]?code|security[-_ ]?code|auth(?:entication)?[-_ ]?code|sms[-_ ]?code/i;
    const CARD = /card[-_ ]?(?:number|num|no)|cardnumber|kartennummer|(?:^|[^a-z])(?:cvc|cvv|csc|ccnum|cc-?number)(?:[^a-z]|$)/i;
    const CARD_FRAMES = "iframe[name*='card' i], iframe[title*='card' i], iframe[title*='payment' i], iframe[src*='js.stripe.com' i]";
    const CARD_FIELDS = "input[autocomplete^='cc-' i], input[name*='cardnumber' i], input[name*='card-number' i], input[name*='card_number' i], input[name*='cvc' i], input[name*='cvv' i], input[id*='cardnumber' i], input[id*='card-number' i]";
    // Every element below a root, open shadow trees included.
    const every = function* (root) {
        for (const el of root.querySelectorAll("*")) {
            yield el;
            if (el.shadowRoot) yield* every(el.shadowRoot);
        }
    };
    const takesCard = () => {
        for (const el of every(document)) if (el.matches(CARD_FIELDS) || el.matches(CARD_FRAMES)) return true;
        return false;
    };
    // Why nobody but the person may see what this field holds, or null.
    const secret = (el) => {
        if (!editable(el)) return null;
        const type = inputType(el);
        if (el.localName === "input") {
            const drawn = getComputedStyle(el).webkitTextSecurity;
            if (drawn && drawn !== "none") return "password";
            const short = (box) => box.maxLength > 0 && box.maxLength <= 2;
            const scope = el.form || (el.parentElement && el.parentElement.parentElement) || el.parentElement || el;
            const boxes = Array.from(scope.querySelectorAll("input")).filter(short).length;
            const numeric = /^(numeric|decimal|tel)$/i.test(el.getAttribute("inputmode") || "") || type === "tel" || type === "number";
            if (scope.querySelector("input[autocomplete~='one-time-code' i]") || (short(el) && (boxes >= 4 || (numeric && boxes >= 3)))) return "one-time-code";
        }
        const tokens = cut(el.getAttribute("autocomplete")).toLowerCase().split(/\s+/);
        const labels = Array.from(el.labels || []).map((label) => label.textContent);
        const hints = cut(["name", "id", "placeholder", "aria-label", "inputmode"].map((name) => el.getAttribute(name)).concat(labels).filter(Boolean).join(" "), 1000);
        if (type === "password" || tokens.includes("current-password") || tokens.includes("new-password") || PASSWORD.test(hints)) return "password";
        if (tokens.includes("one-time-code") || CODE.test(hints)) return "one-time-code";
        if (tokens.some((token) => token.startsWith("cc-")) || CARD.test(hints)) return "payment-card";
        return null;
    };
    const held = (el) => "value" in el ? String(el.value == null ? "" : el.value) : String(el.innerText || "");
    // What one document's refs name. It is of this world alone, and gone with the document.
    const refs = (number) => {
        const known = globalThis.heinzelRefs;
        if (known && known.document === number) return known;
        return globalThis.heinzelRefs = { document: number, ids: new WeakMap(), elements: new Map() };
    };
    const named = (number, ref) => {
        const el = refs(number).elements.get(ref)?.deref();
        return el && el.isConnected ? el : null;
    };

    """#

    /// The visible text of the page, as the person sees it. What an input or a text area holds is not part of it; what any
    /// other field holds is, so the secret ones are taken out, the longest first: one may hold another's text. Of a select
    /// all options are part of it, not which one is chosen; those of a secret one are taken out too, and the only option
    /// of one on a page that takes a card.
    private static let textBody = #"""
    let all = String((document.body && document.body.innerText) || "");
    const card = takesCard();
    const shown = [];
    for (const el of every(document)) {
        if (["input", "textarea"].includes(el.localName) || !editable(el)) continue;
        if (!(secret(el) || (card && !(el.localName === "select" && el.options.length > 1)))) continue;
        shown.push(String(el.innerText || "").trim());
    }
    shown.sort((a, b) => b.length - a.length);
    for (const value of shown) if (value) all = all.split(value).join("");
    all = all.slice(0, 200000);
    return { content: all.slice(0, limit), truncated: all.length > limit };
    """#

    /// The boxes a picture must not show: secret fields that hold something, every filled field of a page that takes a
    /// card, and every frame that shows: what stands in one is another document, which is not asked. What stands in a field
    /// that is no input may show outside the field's own box, or the field has none: its text and elements count too.
    private static let secretsBody = #"""
    const card = takesCard();
    const boxes = [];
    const add = (box) => { if (box.width > 0 && box.height > 0) boxes.push([box.left, box.top, box.width, box.height]); };
    const inside = (root) => {
        const range = document.createRange();
        range.selectNodeContents(root);
        const found = Array.from(range.getClientRects());
        for (const el of root.querySelectorAll("*")) {
            for (const box of el.getClientRects()) found.push(box);
            if (el.shadowRoot) for (const box of inside(el.shadowRoot)) found.push(box);
        }
        return found;
    };
    for (const el of every(document)) {
        const frame = el.matches("iframe, frame, object, embed") &&
            el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
        if (!frame && !(editable(el) && (card || secret(el)))) continue;
        const parts = frame || ["input", "textarea", "select"].includes(el.localName) ? [] :
            inside(el).concat(el.shadowRoot ? inside(el.shadowRoot) : []);
        if (!frame && !parts.length && held(el).trim() === "") continue;
        add(el.getBoundingClientRect());
        parts.forEach(add);
    }
    return { boxes };
    """#

    private static let scrollBody = #"""
    let start = null;
    if (root !== null) {
        start = named(number, root);
        if (!start) return { stale: true };
        start.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    } else {
        start = document.elementFromPoint(x === null ? innerWidth / 2 : x, y === null ? innerHeight / 2 : y);
        while (start && start.shadowRoot) {
            const inner = start.shadowRoot.elementFromPoint(x === null ? innerWidth / 2 : x, y === null ? innerHeight / 2 : y);
            if (!inner || inner === start) break;
            start = inner;
        }
    }
    const across = direction === "left" || direction === "right";
    const by = direction === "up" || direction === "left" ? -step : step;
    const page = document.scrollingElement || document.documentElement;
    // Like a wheel over that place: the nearest box around it that can still go that way, else the page.
    const goes = (el) => {
        if (el === page) return true;
        const style = getComputedStyle(el);
        if (!/^(auto|scroll|overlay)$/.test(across ? style.overflowX : style.overflowY)) return false;
        const at = across ? el.scrollLeft : el.scrollTop;
        const end = across ? el.scrollWidth - el.clientWidth : el.scrollHeight - el.clientHeight;
        return by < 0 ? at > 0 : at < end - 1;
    };
    let node = start;
    while (node && node !== page && !(node.nodeType === 1 && goes(node))) node = node.parentNode || node.host;
    (node && node.nodeType === 1 ? node : page).scrollBy({ left: across ? by : 0, top: across ? 0 : by, behavior: "instant" });
    return {};
    """#

    /// The page as indented lines, `- role "name" value="..." [ref_N]`, as `outline` in `browser-agent.js` writes them.
    private static let readBody = #"""
    const state = refs(number);
    const first = root === null ? document.body || document.documentElement : named(number, root);
    if (!first) return root === null ? { content: "", truncated: false, last } : { stale: true };
    const INTERACTIVE = new Set(["button", "link", "textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "slider",
        "spinbutton", "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "option", "listbox", "treeitem"]);
    const VALUED = new Set(["textbox", "searchbox", "combobox", "slider", "spinbutton"]);
    // Roles that are named by what stands in them.
    const SAID = new Set(["button", "link", "heading", "checkbox", "radio", "switch", "menuitem", "menuitemcheckbox", "menuitemradio",
        "tab", "option", "treeitem", "cell", "columnheader", "rowheader", "gridcell", "tooltip"]);
    const FIXED = { button: "button", summary: "button", textarea: "textbox", option: "option", nav: "navigation", main: "main",
        aside: "complementary", ul: "list", ol: "list", li: "listitem", table: "table", tr: "row", td: "cell", th: "columnheader",
        article: "article", dialog: "dialog", fieldset: "group", figure: "figure", form: "form", iframe: "Iframe", section: "region",
        h1: "heading", h2: "heading", h3: "heading", h4: "heading", h5: "heading", h6: "heading", video: "Video", audio: "Audio" };
    const TYPED = { button: "button", submit: "button", reset: "button", image: "button", file: "button", checkbox: "checkbox",
        radio: "radio", range: "slider", number: "spinbutton", search: "searchbox" };
    const roleOf = (el) => {
        const given = cut(el.getAttribute("role"), 40).split(" ")[0].toLowerCase();
        if (given) return ["none", "presentation", "generic"].includes(given) ? null : given;
        if (el.localName === "a" || el.localName === "area") return el.hasAttribute("href") ? "link" : null;
        if (el.localName === "input") return el.type === "hidden" ? null : TYPED[el.type] || (el.list ? "combobox" : "textbox");
        if (el.localName === "select") return el.multiple || el.size > 1 ? "listbox" : "combobox";
        if (el.localName === "img") return el.getAttribute("alt") === "" ? null : "image";
        if (el.isContentEditable && !(el.parentElement && el.parentElement.isContentEditable)) return "textbox";
        return Object.hasOwn(FIXED, el.localName) ? FIXED[el.localName] : null;
    };
    // Never what a field holds: a label's own words, without the fields in it.
    const words = (el) => {
        let said = "";
        const add = (node) => {
            if (said.length > 1000) return;
            if (node.nodeType === 3) said += node.data;
            else if (node.nodeType === 1 && !["script", "style", "template", "noscript"].includes(node.localName) &&
                (node === el || !editable(node)) && getComputedStyle(node).display !== "none") {
                if (node.localName === "img") said += ` ${node.getAttribute("alt") || ""} `;
                for (const child of (node.shadowRoot || node).childNodes) add(child);
                if (getComputedStyle(node).display !== "inline") said += " ";
            }
        };
        add(el);
        return said;
    };
    const nameOf = (el, role) => {
        const by = cut(el.getAttribute("aria-labelledby"), 400);
        const scope = el.getRootNode();
        const labelled = by && scope.getElementById ? by.split(" ").map((id) => scope.getElementById(id)).filter((label) => label && !(editable(label) && secret(label))).map(words).join(" ") : "";
        const pressed = el.localName === "input" && ["button", "submit", "reset"].includes(el.type) ? el.value : "";
        return cut(cut(labelled) || el.getAttribute("aria-label") || cut(Array.from(el.labels || []).map(words).join(" ")) || pressed ||
            (SAID.has(role) && !editable(el) ? words(el) : "") || el.getAttribute("alt") || el.getAttribute("title") || el.getAttribute("placeholder") || "");
    };
    const card = takesCard();
    const lines = [];
    let size = 0, values = 0, seen = 0;
    const put = (depth, line) => {
        const whole = "  ".repeat(Math.min(depth, 20)) + line;
        lines.push(whole);
        size += whole.length + 1;
    };
    const walk = (node, depth, above, level) => {
        // One line more than fits is enough to know that there is more.
        if (size > limit + 1 || level > 600 || depth > 40 || ++seen > 200000) return;
        if (node.nodeType === 3) {
            const said = cut(node.data);
            if (said && !interactive && said !== above && getComputedStyle(node.parentElement || document.body).visibility === "visible") put(depth, `- text ${JSON.stringify(said)}`);
            return;
        }
        if (node.nodeType !== 1 || ["script", "style", "template", "noscript", "head"].includes(node.localName)) return;
        const style = getComputedStyle(node);
        if (style.display === "none" || node.getAttribute("aria-hidden") === "true") return;
        const role = roleOf(node);
        const field = editable(node);
        let shown = false, name = "";
        if (role && style.visibility === "visible") {
            name = nameOf(node, role);
            const usable = INTERACTIVE.has(role) || node.tabIndex >= 0;
            shown = interactive ? usable : Boolean(name) || usable;
        }
        if (shown) {
            let ref = state.ids.get(node);
            if (!ref) {
                ref = ++last;
                state.ids.set(node, ref);
                state.elements.set(ref, new WeakRef(node));
            }
            let value = "";
            if (VALUED.has(role) && field && ++values <= 40 && !card && !secret(node)) {
                const holds = node.localName === "select" ? Array.from(node.selectedOptions).map((option) => option.label).join(", ") : held(node);
                if (cut(holds)) value = ` value=${JSON.stringify(cut(holds, 100))}`;
            }
            put(depth, `- ${role}${name ? ` ${JSON.stringify(name)}` : ""}${value} [ref_${ref}]`);
        }
        // What stands in a field is its value, and was said or left out above.
        if (field) return;
        const children = node.localName === "slot" && node.assignedNodes().length ? node.assignedNodes() : (node.shadowRoot || node).childNodes;
        for (const child of children) walk(child, shown ? depth + 1 : depth, shown ? name : above, level + 1);
    };
    walk(first, 0, "", 0);
    const all = lines.join("\n");
    return { content: all.slice(0, limit), truncated: all.length > limit, last };
    """#
}
#endif
