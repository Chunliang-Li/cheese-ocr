// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import AppKit
import SwiftUI

/// NSTextView preserves exact pasted Unicode and provides Undo, Find, and selection.
struct ProofEditor: NSViewRepresentable {
    let studio: Studio
    let jobID: UUID
    let page: Int
    let value: String
    let fontSize: CGFloat
    let focusToken: Int
    let focusRow: Int?
    let enabled: Bool
    let visible: Bool
    func makeCoordinator() -> Coordinator { Coordinator(self) }
    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSTextView.scrollableTextView()
        let text = scroll.documentView as! NSTextView
        text.isRichText = false
        text.importsGraphics = false
        text.allowsUndo = true
        text.isAutomaticQuoteSubstitutionEnabled = false
        text.isAutomaticDashSubstitutionEnabled = false
        text.isAutomaticSpellingCorrectionEnabled = false
        text.isAutomaticTextReplacementEnabled = false
        text.isAutomaticLinkDetectionEnabled = false
        text.isContinuousSpellCheckingEnabled = false
        text.isGrammarCheckingEnabled = false
        text.isAutomaticDataDetectionEnabled = false
        text.isAutomaticTextCompletionEnabled = false
        text.isAutomaticTextReplacementEnabled = false
        text.usesFindBar = true
        text.isIncrementalSearchingEnabled = true
        text.textContainerInset = NSSize(width: 14,height: 15)
        text.textContainer?.widthTracksTextView = true
        text.isHorizontallyResizable = false
        text.isVerticallyResizable = true
        text.delegate = context.coordinator
        text.setAccessibilityLabel("识别结果校对")
        return scroll
    }
    func updateNSView(_ scroll: NSScrollView, context: Context) {
        let state = context.coordinator
        state.parent = self
        guard let text = scroll.documentView as? NSTextView else { return }
        state.updating = true
        defer { state.updating = false }
        if !visible, text.window?.firstResponder === text { text.window?.makeFirstResponder(nil) }
        text.isSelectable = visible
        text.isEditable = visible && enabled
        guard visible else { return }
        let replace = !text.string.utf8.elementsEqual(value.utf8)
        if replace {
            text.string = value
            text.undoManager?.removeAllActions(withTarget: text)
            text.setSelectedRange(NSRange(location:0,length:0))
            text.scrollToBeginningOfDocument(nil)
        }
        if replace || state.size != fontSize {
            state.size = fontSize
            let font = NSFont(name:"TimesNewRomanPSMT",size:fontSize) ?? .systemFont(ofSize:fontSize)
            let style = NSMutableParagraphStyle()
            style.lineSpacing = 5
            style.paragraphSpacing = 7
            style.lineBreakMode = .byWordWrapping
            text.defaultParagraphStyle = style
            let attrs: [NSAttributedString.Key:Any] = [.font:font,.paragraphStyle:style,.foregroundColor:NSColor.textColor]
            text.textStorage?.setAttributes(attrs,range:NSRange(location:0,length:(value as NSString).length))
            text.typingAttributes = attrs
        }
        if focusToken != state.token {
            state.token = focusToken
            guard let row = focusRow else { return }
            let string = value as NSString
            var here = 0
            for _ in 0..<row {
                let range = string.lineRange(for: NSRange(location:here,length:0))
                here = NSMaxRange(range)
                if here >= string.length { return }
            }
            var range = string.lineRange(for:NSRange(location:here,length:0))
            if range.length > 0 && string.character(at:NSMaxRange(range)-1) == 10 { range.length -= 1 }
            text.window?.makeFirstResponder(text)
            text.setSelectedRange(range)
            text.scrollRangeToVisible(range)
        }
    }

    @MainActor final class Coordinator: NSObject, NSTextViewDelegate {
        var parent: ProofEditor
        var token: Int
        var size: CGFloat = 0
        var updating = false
        init(_ view: ProofEditor) { parent = view; token = view.focusToken }
        func textDidChange(_ notification: Notification) {
            if let text = notification.object as? NSTextView, !updating {
                parent.studio.edit(text.string, job:parent.jobID, page:parent.page)
            }
        }
        func textViewDidChangeSelection(_ notification: Notification) {
            guard let view = notification.object as? NSTextView, !updating,
                  parent.studio.selected == parent.jobID, parent.studio.current?.page == parent.page else { return }
            let range = view.selectedRange()
            let ns = view.string as NSString
            guard NSMaxRange(range) <= ns.length else { return }
            let row = ns.substring(to:range.location).utf8.filter { $0 == 10 }.count
            let aligned = parent.studio.current?.current?.hasMatchingLines == true
            let selected = range.length == 0 ? "" : ns.substring(with: range)
            let codes = selected.unicodeScalars.prefix(7).map { String(format:"U+%04X", $0.value) }.joined(separator:" ")
            parent.studio.unicode = codes + (selected.unicodeScalars.count > 7 ? " …" : "")
            parent.studio.selectedRow = aligned ? row : nil
        }
    }
}
