#if os(macOS)
import AppKit
import WebKit

/// What an agent gets of one page: its elements, its text, a picture, and scrolling (ADR 0162).
///
/// The scripts are the fixed texts of this file; what an agent sends goes in as arguments, never into the text. They run in
/// a world of their own (`WKContentWorld`), so a script of the page can neither see them nor replace what they use.
/// What a password, one-time-code, card or key field holds never leaves the page: the reader leaves the value out, and a
/// picture has a grey box in its place. Frames of other documents are not read, and a picture has a grey box over them.
/// ADR 0162 names the limits: a closed shadow root, what a stylesheet draws, and names in other languages.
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

    /// Fields, what they are called, what they hold, and which of them only the person may see.
    ///
    /// One function says what a field is called, `naming`: the reader shows no name that did not come from it, and `judge`
    /// puts it into the one list that every rule reads, with the attributes and what stands around the field. So a new way
    /// to name a field goes in there and is checked by that. In doubt a field is secret: one that nothing names is, one
    /// whose names only say "code", "key" or "digits", and one with a card number in it, whatever its name. `judge` gives every
    /// reason it finds, so that the order of its rules decides nothing: a page takes a card if any field has that reason.
    private static let library = #"""
    const cut = (value, limit = 200) => String(value == null ? "" : value).replace(/\s+/g, " ").trim().slice(0, limit);
    const inputType = (el) => el.localName === "input" ? cut(el.type).toLowerCase() : "";
    const roleGiven = (el) => cut(el.getAttribute("role"), 40).split(" ")[0].toLowerCase();
    const PRESSED = ["button", "submit", "reset", "image", "checkbox", "radio", "file", "range", "color", "hidden"];
    // A field by itself, and not only a part of what is written in one.
    const control = (el) => (el.localName === "input" && !PRESSED.includes(inputType(el))) || el.localName === "textarea" ||
        el.localName === "select" || ["textbox", "searchbox"].includes(roleGiven(el));
    const editable = (el) => control(el) || el.isContentEditable === true;
    const whole = (el) => control(el) || !(el.parentElement && el.parentElement.isContentEditable);
    // What is drawn in a node: a shadow tree in place of its children, and in a slot what was given to it.
    const flat = (node) => Array.from(node.localName === "slot" && node.assignedNodes().length ? node.assignedNodes() :
        (node.shadowRoot || node).childNodes);
    const over = (node) => node.assignedSlot || node.parentNode || node.host || null;
    const inField = (node) => {
        for (; node; node = over(node)) if (node.nodeType === 1 && editable(node)) return true;
        return false;
    };
    // Every element below a root, open shadow trees included.
    const every = function* (root) {
        for (const el of root.querySelectorAll("*")) {
            yield el;
            if (el.shadowRoot) yield* every(el.shadowRoot);
        }
    };
    // Never what a field holds: an element's own words, without the fields in it.
    const words = (el) => {
        let said = "";
        const add = (node) => {
            if (said.length > 1000) return;
            if (node.nodeType === 3) said += node.data;
            else if (node.nodeType === 1 && !["script", "style", "template", "noscript"].includes(node.localName) &&
                (node === el || !editable(node)) && getComputedStyle(node).display !== "none") {
                if (node.localName === "img") said += ` ${node.getAttribute("alt") || ""} `;
                for (const child of flat(node)) add(child);
                if (getComputedStyle(node).display !== "inline") said += " ";
            }
        };
        add(el);
        return said;
    };
    const component = (el) => Boolean(el.shadowRoot) || el.localName.includes("-");
    // What an element is called. `shown`: the names a reader may show, the first one first; `own` are the words in it, for
    // one that is no field. `behind`: the same labels with what is hidden in them. `described`: what is said about it.
    const naming = (el, own = "") => {
        const root = el.getRootNode();
        const pointed = (attribute, property) => {
            const ids = String(el.getAttribute(attribute) || "").split(/\s+/).filter(Boolean);
            return Array.from(new Set(ids.map((id) => root.getElementById ? root.getElementById(id) : null).concat(Array.from(el[property] || [])))).filter(Boolean);
        };
        let labels = Array.from(el.labels || []);
        // A label names no element but a form's own; the page means it all the same.
        if (!el.labels && root.querySelectorAll && ((editable(el) && whole(el)) || component(el)))
            labels = Array.from(root.querySelectorAll("label")).filter((label) => label.contains(el) || (el.id && label.htmlFor === el.id));
        const labelled = pointed("aria-labelledby", "ariaLabelledByElements");
        const said = (list) => cut(list.filter((label) => !inField(label)).map(words).join(" "), 2000);
        const given = (name) => cut(el.getAttribute(name), 2000);
        const text = (label) => cut(`${label.textContent} ${label.getAttribute("aria-label") || ""} ${label.getAttribute("title") || ""}`, 2000);
        return {
            shown: [said(labelled), given("aria-label"), said(labels), cut(own, 2000), given("alt"), given("title"), given("placeholder")],
            behind: labelled.concat(labels).map(text),
            described: pointed("aria-describedby", "ariaDescribedByElements").map(text),
        };
    };
    // What the things around a field say about it: a label, a group, and the component whose part it is.
    const around = (el) => {
        const found = [];
        for (let node = over(el); node; node = over(node)) {
            if (node.nodeType !== 1) continue;
            if (node.localName === "label") found.push(cut(words(node), 2000), cut(node.textContent, 2000));
            if (!component(node) && node.localName !== "fieldset" && !["group", "radiogroup"].includes(roleGiven(node))) continue;
            const { shown, behind } = naming(node);
            found.push(node.localName, ...shown, ...behind, ...["id", "name", "label", "autocomplete"].map((name) => cut(node.getAttribute(name))));
            for (const child of node.children) if (child.localName === "legend") found.push(cut(words(child), 2000), cut(child.textContent, 2000));
        }
        return found;
    };
    // Names as plain lower-case words: no accents, no invisible characters, and `cardNumber` and `card[number]` as two.
    const plain = (names) => {
        const text = names.filter(Boolean).join(" ").normalize("NFKD").replace(/[\p{M}\p{Cf}]/gu, "");
        const apart = text.replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/([A-Z])([A-Z][a-z])/g, "$1 $2");
        return `${text} ${apart}`.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ");
    };
    const PASSWORD = /passw|pass ?(?:word|wort|code|phrase|key)|kennwort|geheim|(?:^|[^a-z])(?:pwd|pin|pin ?code)(?:[^a-z]|$)/;
    const CODE = /(?:^|[^a-z])(?:otp|totp|mfa|2 ?fa|m?tan)(?:[^a-z]|$)|one ?time|authenticator|(?:verification|security|auth(?:entication|orization)?|sms|login|access|confirmation|recovery|backup) ?code/;
    const CARD = /card ?(?:num|no|nr|code|verif|security)|(?:credit|debit|kredit|giro|bank) ?(?:card|karte)|karten? ?(?:nummer|nr)|pru?e?f(?:nummer|ziffer)|(?:^|[^a-z])(?:cvc|cvv|csc|cvn|ccnum|cc ?(?:number|num|no|csc|cvc))(?:[^a-z]|$)/;
    const KEY = /(?:api|app|auth|access|client|session|activation|secret|private|license|licence|encryption|signing|ssh|gpg|pgp|product|recovery|master|service) ?keys?(?:[^a-z]|$)|secret(?!ar)|tokens?(?:[^a-z]|$)|mnemonic|(?:seed|recovery|backup) ?(?:phrase|words)|schlu?e?ssel/;
    // A name that says only "code", "key" or "digits" leaves it open; these codes, and the keys of a keyboard, are none.
    const OPEN = /(?:codes?|(?:^|[^a-z])keys?|digits?|ziffern?|stellige[nrs]?)(?:[^a-z]|$)/;
    const KNOWN = /(?:^|[^a-z])(?:(?:post|postal|zip|country|area|dial(?:l?ing)?|source|language|currency|bar|qr) ?codes?|(?:arrow|cursor|tab|esc|escape|space|shift|(?:the|press) (?:enter|return)) ?keys?)(?![a-z])/g;
    // Of a field's own names only: as a class, "card" is a part of the layout.
    const ALONE = /(?:^|[^a-z])(?:pass|card)(?:[^a-z]|$)/;
    // 13 to 19 digits whose last one checks the others, as on every payment card; more digits may stand beside them.
    const checks = (digits) => Array.from(digits).reverse().reduce((sum, digit, at) =>
        sum + (at % 2 ? [0, 2, 4, 6, 8, 1, 3, 5, 7, 9][digit] : Number(digit)), 0) % 10 === 0;
    // Digits of every script as 0 to 9. In each script the ten stand in a row, so the ones before a digit say which it is.
    const DIGIT = /\p{Decimal_Number}/u;
    const digit = (one) => {
        let before = 0;
        while (DIGIT.test(String.fromCodePoint(one.codePointAt(0) - before - 1))) before++;
        return String(before % 10);
    };
    const figures = (text) => text.normalize("NFKD").replace(/(?![0-9])\p{Decimal_Number}/gu, digit)
        .replace(/[\u3007\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d]/g, (one) => "\u3007\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d".indexOf(one));
    // Whatever is no letter and no number may stand between the digits, line ends, too, and two letters that look like none.
    const BETWEEN = "(?:[^\\p{L}\\p{N}]|[\\u30fc\\u1160])";
    const RUN = new RegExp(`\\d+(?:${BETWEEN}+\\d+)*`, "gu");
    const cardNumber = (text) => (figures(text.slice(0, 200000)).match(RUN) || []).some((run) => {
        const parts = run.split(/\D+/);
        return parts.some((_, from) => {
            let digits = "";
            for (let at = from; at < parts.length && digits.length < 19; at++) {
                digits += parts[at];
                if (digits.length >= 13 && digits.length <= 19 && checks(digits)) return true;
            }
            return false;
        });
    });
    // What stands in a field; `value` of a list item or a button that can be written in is another thing.
    const held = (el) => ["input", "textarea", "select"].includes(el.localName) ? String(el.value == null ? "" : el.value) : String(el.innerText || "");
    // The same with what a shadow tree or a slot in it shows, which `innerText` leaves out.
    const drawnText = (el) => {
        if (![el, ...every(el)].some((node) => node.shadowRoot || node.localName === "slot")) return "";
        let said = "";
        const add = (node) => {
            if (said.length > 200000) return;
            if (node.nodeType === 3) said += node.data;
            else if (node.nodeType === 1 && !["script", "style", "template", "noscript"].includes(node.localName)) {
                const { display } = getComputedStyle(node);
                if (display === "none") return;
                for (const child of flat(node)) add(child);
                if (display !== "inline" && display !== "contents") said += " ";
            }
        };
        add(el);
        return said;
    };
    // The fields that hold one card number together, in boxes of the same size (the last of several may be shorter) or as 4, 6
    // and the rest. A telephone number beside a zip code is none.
    let pieces = null;
    const inBoxes = (el) => {
        if (pieces) return pieces.has(el);
        pieces = new Set();
        let row = [];
        for (const box of every(document)) {
            if (!editable(box) || !whole(box) || box.localName === "select") continue;
            const text = figures((held(box) || drawnText(box)).slice(0, 200)).replace(new RegExp(BETWEEN, "gu"), "");
            if (!text) continue;
            row = /^\d{1,12}$/.test(text) ? [...row.slice(-18), { box, text }] : [];
            for (let from = 0; from < row.length - 1; from++) {
                const some = row.slice(from), sizes = some.map(({ text }) => text.length), last = sizes.pop();
                const digits = some.map(({ text }) => text).join("");
                const alike = (last === sizes[0] || (last < sizes[0] && sizes.length > 2)) && sizes.every((size) => size === sizes[0]);
                if (digits.length >= 13 && digits.length <= 19 && (alike || String(sizes) === "4,6") && checks(digits)) some.forEach(({ box }) => pieces.add(box));
            }
        }
        return pieces.has(el);
    };
    const judged = new Map();
    const reasons = (el) => {
        if (!judged.has(el)) judged.set(el, editable(el) ? judge(el) : []);
        return judged.get(el);
    };
    // Why nobody but the person may see what this field holds, or null.
    const secret = (el) => reasons(el)[0] || null;
    // Every reason that holds, not only the first: one must not hide from `takesCard` that a card is typed in here, too.
    const judge = (el) => {
        const found = [];
        const type = inputType(el);
        const drawn = getComputedStyle(el).webkitTextSecurity;
        if (type === "password" || (drawn && drawn !== "none")) found.push("password");
        if (el.localName === "input") {
            const short = (box) => box.maxLength > 0 && box.maxLength <= 2;
            const scope = el.form || (el.parentElement && el.parentElement.parentElement) || el.parentElement || el;
            const boxes = Array.from(scope.querySelectorAll("input")).filter(short).length;
            const numeric = /^(numeric|decimal|tel)$/i.test(el.getAttribute("inputmode") || "") || type === "tel" || type === "number";
            if (scope.querySelector("input[autocomplete~='one-time-code' i]") || (short(el) && (boxes >= 4 || (numeric && boxes >= 3)))) found.push("one-time-code");
        }
        const { shown, behind, described } = naming(el);
        const own = ["name", "id", "label"].map((name) => cut(el.getAttribute(name), 2000)).concat(shown, behind);
        // A handler is a script of the page and names nothing; every class is a name of its own.
        const attributes = Array.from(el.attributes).filter(({ name }) => name !== "value" && name !== "style" && !name.startsWith("on"))
            .flatMap(({ name, value }) => name === "class" ? cut(value, 2000).split(" ") : [cut(value, 2000)]);
        const names = [...own, ...attributes, ...described, ...(whole(el) ? around(el) : [])];
        const all = plain(names);
        const tokens = cut(el.getAttribute("autocomplete")).toLowerCase().split(/\s+/);
        const holds = () => el.localName === "select" ? Array.from(el.options).flatMap((option) => [option.label, option.value]) : [held(el), drawnText(el)];
        if (PASSWORD.test(all)) found.push("password");
        if (tokens.includes("one-time-code") || CODE.test(all)) found.push("one-time-code");
        if (tokens.some((token) => token.startsWith("cc-")) || CARD.test(all) || own.some((name) => /^ ?(?:card ?)+$/.test(plain([name]))) ||
            (whole(el) && (holds().some(cardNumber) || inBoxes(el)))) found.push("payment-card");
        // Each name by itself: "Country" beside "code" is no country code.
        if (KEY.test(all) || ALONE.test(plain(own)) || names.some((name) => OPEN.test(plain([name]).replace(KNOWN, " ")))) found.push("key");
        if (!found.length && whole(el) && !/\p{L}/u.test(shown.find(Boolean) || "")) found.push("unnamed");
        return found;
    };
    const CARD_FRAMES = "iframe[name*='card' i], iframe[title*='card' i], iframe[title*='payment' i], iframe[src*='js.stripe.com' i]";
    const CARD_FIELDS = "input[autocomplete^='cc-' i], input[name*='cardnumber' i], input[name*='card-number' i], input[name*='card_number' i], input[name*='cvc' i], input[name*='cvv' i], input[id*='cardnumber' i], input[id*='card-number' i]";
    const takesCard = () => {
        for (const el of every(document))
            if (el.matches(CARD_FIELDS) || el.matches(CARD_FRAMES) || (editable(el) && whole(el) && reasons(el).includes("payment-card"))) return true;
        return false;
    };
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
    /// other field holds is, except a secret one: the text is then put together from the parts around it, so what the field
    /// holds is never in it. Of a select all options are part of it, not which one is chosen; those of a secret one are
    /// not, nor the only option of one on a page that takes a card or of one that nothing names.
    private static let textBody = #"""
    const card = takesCard();
    const gone = new Set(), above = new Set();
    for (const el of every(document)) {
        if (["input", "textarea"].includes(el.localName) || !editable(el)) continue;
        const why = secret(el);
        if (!why && !card) continue;
        if ((!why || why === "unnamed") && el.localName === "select" && el.options.length > 1) continue;
        gone.add(el);
        for (let node = el; node && !above.has(node); node = over(node)) above.add(node);
    }
    // "\u0001" stands where a block begins or ends.
    const said = (node, level) => {
        if (gone.has(node) || level > 600) return "";
        if (node.nodeType === 3) {
            const around = node.parentElement || node.parentNode.host;
            return around && getComputedStyle(around).visibility === "visible" ? node.data.replace(/\s+/g, " ") : "";
        }
        if (node.nodeType !== 1 || ["script", "style", "template", "noscript", "input", "textarea"].includes(node.localName)) return "";
        if (node.localName === "br") return "\u0001";
        const display = getComputedStyle(node).display;
        if (display === "none" || (display !== "contents" && !node.checkVisibility())) return "";
        const text = above.has(node) || typeof node.innerText !== "string" ? flat(node).map((child) => said(child, level + 1)).join("") :
            `${/^\s/.test(node.textContent) ? " " : ""}${node.innerText}${/\s$/.test(node.textContent) ? " " : ""}`;
        if (display === "table-cell") return `${text}\t`;
        return /^(?:inline|contents|ruby)/.test(display) ? text : `\u0001${text}\u0001`;
    };
    const body = document.body;
    let all = !body ? "" : gone.size ? said(body, 0).replace(/[^\S\n]*\u0001[\s\u0001]*/g, "\n").trim() : String(body.innerText || "");
    all = all.slice(0, 200000);
    return { content: all.slice(0, limit), truncated: all.length > limit };
    """#

    /// The boxes a picture must not show: secret fields that hold something, every filled field of a page that takes a
    /// card, and every frame that shows: what stands in one is another document, which is not asked. What stands in a field
    /// that is no input may show outside the field's own box, or the field has none: its text and elements count too, also
    /// those a slot in it shows.
    private static let secretsBody = #"""
    const card = takesCard();
    const boxes = [];
    const add = (box) => { if (box.width > 0 && box.height > 0) boxes.push([box.left, box.top, box.width, box.height]); };
    const inside = (node, found) => {
        for (const child of flat(node)) {
            if (child.nodeType === 3) {
                const range = document.createRange();
                range.selectNodeContents(child);
                found.push(...range.getClientRects());
            } else if (child.nodeType === 1) {
                found.push(...child.getClientRects());
                inside(child, found);
            }
        }
        return found;
    };
    for (const el of every(document)) {
        const frame = el.matches("iframe, frame, object, embed") &&
            el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
        if (!frame && !(editable(el) && (card || secret(el)))) continue;
        const parts = frame || ["input", "textarea", "select"].includes(el.localName) ? [] : inside(el, []);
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
    let first = root === null ? document.body || document.documentElement : named(number, root);
    if (!first) return root === null ? { content: "", truncated: false, last } : { stale: true };
    // A part that stands in a field by now is read as that field.
    for (let node = over(first); node; node = over(node)) if (node.nodeType === 1 && editable(node)) first = node;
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
        const given = roleGiven(el);
        if (given) return ["none", "presentation", "generic"].includes(given) ? null : given;
        if (el.localName === "a" || el.localName === "area") return el.hasAttribute("href") ? "link" : null;
        if (el.localName === "input") return el.type === "hidden" ? null : TYPED[el.type] || (el.list ? "combobox" : "textbox");
        if (el.localName === "select") return el.multiple || el.size > 1 ? "listbox" : "combobox";
        if (el.localName === "img") return el.getAttribute("alt") === "" ? null : "image";
        if (el.isContentEditable && !(el.parentElement && el.parentElement.isContentEditable)) return "textbox";
        return Object.hasOwn(FIXED, el.localName) ? FIXED[el.localName] : null;
    };
    // What a page repeats of a value left out in the field's own name is no name, nor is a card number.
    const bare = (value) => figures(String(value)).replace(/[^\p{L}\p{N}]+/gu, "").toLowerCase();
    const nameOf = (el, role) => {
        const pressed = el.localName === "input" && ["button", "submit", "reset"].includes(el.type) ? el.value : "";
        const { shown } = naming(el, editable(el) ? "" : pressed || (SAID.has(role) ? words(el) : ""));
        const field = editable(el);
        const value = field && (card || secret(el)) ? bare(held(el)) : "";
        return cut(shown.find((name) => name && !(value.length > 2 && bare(name).includes(value)) && !(field && cardNumber(name))));
    };
    // A field may hold another one, and shows its words as its own.
    const hides = (el) => secret(el) || [el, el.shadowRoot].some((root) => root && Array.from(every(root)).some(secret));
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
            if (VALUED.has(role) && field && ++values <= 40 && !card && !hides(node)) {
                const holds = node.localName === "select" ? Array.from(node.selectedOptions).map((option) => option.label).join(", ") : held(node);
                if (cut(holds)) value = ` value=${JSON.stringify(cut(holds, 100))}`;
            }
            put(depth, `- ${role}${name ? ` ${JSON.stringify(name)}` : ""}${value} [ref_${ref}]`);
        }
        // What stands in a field is its value, and was said or left out above.
        if (field) return;
        for (const child of flat(node)) walk(child, shown ? depth + 1 : depth, shown ? name : above, level + 1);
    };
    walk(first, 0, "", 0);
    const all = lines.join("\n");
    return { content: all.slice(0, limit), truncated: all.length > limit, last };
    """#
}
#endif
