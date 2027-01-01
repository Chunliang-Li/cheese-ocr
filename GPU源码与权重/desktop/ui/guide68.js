"use strict";
// Keep the editor mounted. The manual never gets file paths, OCR output or an IPC handle.
function bindGuide68(topic) {
  const dialog = document.getElementById("guide68");
  const trigger = document.getElementById("guide-open68");
  const root = document.getElementById("guide-host68").attachShadow({mode:"open"});
  const sheet = document.createElement("link"); sheet.rel = "stylesheet"; sheet.href = "manual/book.css";
  root.append(sheet, document.getElementById("guide-page68").content.cloneNode(true));
  const book = root.getElementById("handbook");
  let reader, restore;
  const sync = () => reader?.setNight(document.documentElement.hasAttribute("data-dark"));
  new MutationObserver(sync).observe(document.documentElement, {attributeFilter:["data-dark"]});

  // The text editor repaints styled spans on blur. Save offsets, not transient DOM nodes.
  function bookmark() {
    const field = document.activeElement;
    const sel = getSelection();
    let a, b;
    if (field.isContentEditable && sel.rangeCount && field.contains(sel.anchorNode) && field.contains(sel.focusNode)) {
      const r = sel.getRangeAt(0), prefix = r.cloneRange();
      prefix.selectNodeContents(field); prefix.setEnd(r.startContainer, r.startOffset);
      a = prefix.toString().length; b = a + r.toString().length;
    } else if (field.matches("input:not([type=password]),textarea") && field.selectionStart != null) {
      a = field.selectionStart; b = field.selectionEnd;
    }
    return () => {
      if (!field.isConnected || !field.getClientRects().length || field === document.body) return;
      field.focus({preventScroll:true});
      if (a == null || document.activeElement !== field) return;
      if (!field.isContentEditable) {field.setSelectionRange(a,b); return;}
      const point = offset => {
        const w = document.createTreeWalker(field, NodeFilter.SHOW_TEXT); let n;
        while ((n=w.nextNode())) {
          if (offset <= n.length) return [n,offset];
          offset -= n.length;
        }
        return [field,field.childNodes.length];
      };
      const range = new Range(); range.setStart(...point(a)); range.setEnd(...point(b));
      sel.removeAllRanges(); sel.addRange(range);
    };
  }
  function open() {
    if (dialog.open) return;
    reader ||= Handbook68.mount(book, () => dialog.close());
    restore = bookmark(); sync(); dialog.showModal(); reader.open(topic());
  }
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    restore?.(); restore = null;
  });
  trigger.addEventListener("mousedown", e => {if (e.button === 0) e.preventDefault()});
  trigger.addEventListener("click", open);
  window.addEventListener("keydown", e => {
    if (e.isComposing || e.key !== "F1" || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault(); e.stopPropagation();
    if (!e.repeat) {if (dialog.open) reader.dismiss(); else open()}
  }, true);
  // WebView can send historyUndo to the last editable field behind a modal,
  // even when Ctrl+Z itself was delivered to the (still empty) search field.
  window.addEventListener("beforeinput", e => {
    if (!dialog.open || e.composedPath().includes(dialog)) return;
    if (e.inputType === "historyUndo" || e.inputType === "historyRedo") {
      e.preventDefault(); e.stopImmediatePropagation();
    }
  }, true);
  dialog.addEventListener("keydown", e => {
    // Let search/editing and the native dialog handle their keys, never the OCR workbench.
    if ((e.ctrlKey || e.metaKey) && ["p","o","s","enter"].includes(e.key.toLowerCase())) e.preventDefault();
    e.stopPropagation();
  });
}
