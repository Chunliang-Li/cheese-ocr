"use strict";
(() => {
  let active;
  const sizes = {body:12, heading:17, note:10, gloss:10.5, example:11.5};
  const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  const positive = n => Number.isFinite(n) && n > 0;
  const text = s => typeof s === "string" ? s : "";
  function node(tag, name, value) {
    const el = document.createElement(tag);
    if (name) el.className = name;
    if (value !== undefined) el.textContent = value;
    return el;
  }

  // 只给单个 CSS 属性赋值，不把校订文字或字体拼进标记与样式表。
  function style(el, source, size, bold) {
    const name = text(source.font).trim();
    const fonts = window.editorFonts66;
    const face = Array.isArray(fonts) && fonts.find(f => f?.name === name);
    if (name && face?.family) el.style.fontFamily = face.family;
    else if (name && /^[\p{L}\p{M}\p{N} ._-]+$/u.test(name)) {
      el.style.fontFamily = `"${name}","Doulos SIL","Charis SIL",SimSun,"SimSun-ExtB",serif`;
    }
    const pt = positive(source.size) ? source.size : size;
    if (pt) el.style.fontSize = clamp(pt, 1, 200) + "pt";
    if (typeof source.bold === "boolean" || bold != null) el.style.fontWeight = (source.bold ?? bold) ? "700" : "400";
    if (["left","center","right"].includes(source.align)) el.style.textAlign = source.align;
  }

  function content(source) {
    const runs = Array.isArray(source.runs) ? source.runs.filter(r => text(r?.text)) : [];
    const joined = runs.map(r => r.text).join("");
    const value = typeof source.text === "string" ? source.text : joined;
    // 过期的局部格式不应覆盖刚校订的正文。
    return {value, runs:joined === value ? runs : []};
  }
  function fill(el, data, start = 0, end = data.value.length) {
    el.replaceChildren();
    function write(parent, value) {
      // 连结号两侧的音标须在同一行，保留原始组合附标，不做 Unicode 归一化。
      for (const part of value.split(/([^\s]\p{M}*[\u0361\u035c][^\s]\p{M}*)/u)) {
        if (part) parent.append(/[\u0361\u035c]/u.test(part) ? node("span", "ts66-join", part) : part);
      }
    }
    if (!data.runs.length) return write(el, data.value.slice(start, end));
    let pos = 0;
    for (const run of data.runs) {
      const next = pos + run.text.length;
      if (next > start && pos < end) {
        const span = node("span", "ts66-run");
        style(span, run);
        write(span, run.text.slice(Math.max(0, start - pos), end - pos));
        el.append(span);
      }
      pos = next;
      if (pos >= end) break;
    }
  }

  function bounds(box, page) {
    if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isFinite)) return null;
    const [x,y,r,b] = box.map((v,i) => clamp(v, 0, i % 2 ? page.height : page.width));
    return r > x && b > y ? {x,y,w:r-x,h:b-y} : null;
  }
  async function original(page) {
    if (!page.preview || !page.blocks.some(b => b?.kind === "figure")) return null;
    const image = new Image();
    image.src = "data:image/jpeg;base64," + text(page.preview);
    try { await image.decode(); return image; } catch { return null; }
  }
  function crop(image, box, label) {
    const canvas = node("canvas", "ts66-figure");
    const x = box.x * image.naturalWidth, y = box.y * image.naturalHeight;
    const w = box.w * image.naturalWidth, h = box.h * image.naturalHeight;
    const ratio = Math.min(1, 4096 / Math.max(w, h));
    canvas.width = Math.max(1, Math.round(w * ratio));
    canvas.height = Math.max(1, Math.round(h * ratio));
    canvas.getContext("2d").drawImage(image, x,y,w,h, 0,0,canvas.width,canvas.height);
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", label);
    return canvas;
  }

  // 先按原网格分配列宽，分页只在没有跨行合并的行缝进行。
  function tableParts(block) {
    const {xs, ys, cells} = block;
    const cols = xs?.length - 1, rows = ys?.length - 1;
    if (!(cols > 0 && rows > 0 && cols * rows <= 65536 && Array.isArray(cells))) return null;
    const table = node("table", "ts66-table"), columns = node("colgroup");
    if (block.borderless === true) table.classList.add("open67");
    const total = xs[cols] - xs[0];
    for (let c = 0; c < cols; c++) {
      const col = node("col");
      col.style.width = 100 * Math.max(0.5 / cols, (xs[c+1] - xs[c]) / total) + "%";
      columns.append(col);
    }
    table.append(columns);
    const sides = new Set(block.borderless_sides || []);
    const headers = clamp(block.header_rows || 0, 0, rows);
    const lines = Array.from({length:rows}, () => node("tr"));
    const ends = lines.map((_,r) => r + 1);
    for (const cell of [...cells].sort((a,b) => a.r - b.r || a.c - b.c)) {
      const {r,c,rs=1,cs=1} = cell;
      if (![r,c,rs,cs].every(Number.isInteger) || r < 0 || c < 0 || rs < 1 || cs < 1 || r+rs > rows || c+cs > cols) return null;
      ends[r] = Math.max(ends[r], r + rs);
      const td = node(r < headers ? "th" : "td"), inner = node("div", "ts66-cell");
      td.rowSpan = rs; td.colSpan = cs; td.dataset.cell = `${r},${c}`;
      if (c === 0 && sides.has("left")) td.style.borderLeft = "none";
      if (r === 0 && sides.has("top")) td.style.borderTop = "none";
      if (c+cs === cols && sides.has("right")) td.style.borderRight = "none";
      if (r+rs === rows && sides.has("bottom")) td.style.borderBottom = "none";
      if (cell.vertical) {
        td.dataset.vertical = "";
        inner.style.height = clamp(240 * (ys[r+rs]-ys[r]) / (ys[rows]-ys[0]), 12, 205) + "mm";
      }
      if (cell.diagonal) td.dataset.diagonal = "";
      style(td, cell, 10.5, r < headers);
      fill(inner, content(cell));
      td.append(inner); lines[r].append(td);
    }
    const groups = [];
    for (let i = 0, end = 0; i < rows;) {
      const start = i;
      do { end = Math.max(end, ends[i++]); } while (i < end);
      if (end <= headers) {
        const head = table.tHead || table.createTHead();
        head.append(...lines.slice(start,end));
      } else groups.push(lines.slice(start,end));
    }
    return {table, groups, cols};
  }

  function compose(page, image, host, warnings) {
    let part = 0, layer, width, height, occupied;
    function sheet() {
      const paper = node("section", "ts66-sheet");
      paper.dataset.page = page.page; paper.dataset.part = ++part;
      paper.setAttribute("aria-label", `原第 ${page.page} 页${part > 1 ? `，续页 ${part-1}` : ""}`);
      layer = node("div", "ts66-copy"); paper.append(layer); host.append(paper);
      width = Math.floor(layer.getBoundingClientRect().width);
      height = Math.floor(layer.getBoundingClientRect().height) - 1;
      if (width < 10 || height < 10) throw Error("未能读取书页尺寸，请检查预览样式。");
      occupied = [];
    }
    sheet();
    let figureNumber = 0;
    for (const block of page.blocks) {
      if (!block) continue;
      const rect = bounds(block.box, page);
      const box = rect && {x:rect.x/page.width, y:rect.y/page.height, w:rect.w/page.width, h:rect.h/page.height};
      const isFigure = block.kind === "figure", isTable = block.kind === "table";
      const w = box ? clamp(box.w * width, isFigure ? 1 : Math.min(width, 70), width) : width;
      const x = clamp((box?.x || 0) * width, 0, width - w);
      let y = 0;
      // 各栏单独避让，字号变大时只下推与之横向相交的内容。
      for (const prev of occupied) if (prev.x < x+w && prev.right > x) y = Math.max(y, prev.bottom);
      const floor = y;
      if (box && part === 1) y = Math.max(y, box.y * height);
      function advance() { sheet(); y = 0; }
      function mount(el, natural = w) {
        el.dataset.kind = block.kind;
        el.style.width = natural + "px"; el.style.left = x + "px"; el.style.top = y + "px";
        layer.append(el);
      }
      function commit(el, scale = 1) {
        const h = Math.ceil(el.getBoundingClientRect().height);
        scale = Math.min(scale, w / Math.max(1, el.scrollWidth), height / Math.max(1, h));
        if (y + h * scale > height) {
          if (floor + h * scale <= height) y = floor;
          else { advance(); layer.append(el); }
        }
        el.style.top = y + "px";
        if (scale < .9999) el.style.transform = `scale(${scale})`;
        const gap = block.kind === "line" ? 0 : block.role === "heading" ? 10 : 6;
        occupied.push({x, right:x+w, bottom:y + h * scale + gap});
      }
      if (isFigure) {
        if (!image || !box) { warnings.add(`第 ${page.page} 页缺少插图原图或定位`); continue; }
        const canvas = crop(image, box, `第 ${page.page} 页插图 ${++figureNumber}`);
        mount(canvas); commit(canvas); continue;
      }
      if (isTable) {
        const parts = tableParts(block);
        if (!parts) throw Error(`第 ${page.page} 页表格网格不完整，请检查行列及合并范围。`);
        const {table,groups,cols} = parts;
        const natural = Math.max(w, cols * 38), scale = w / natural;
        let first = 0;
        do {
          const grid = table.cloneNode(true), body = grid.createTBody();
          mount(grid, natural);
          let end = first;
          while (end < groups.length) {
            const group = groups[end]; body.append(...group);
            const h = Math.ceil(grid.getBoundingClientRect().height) * scale;
            if (y + h > height && end > first) {
              for (const row of group) row.remove();
              break;
            }
            if (y + h > height && y) { advance(); layer.append(grid); grid.style.top = "0px"; }
            end++;
          }
          commit(grid, scale); first = end;
          if (first < groups.length) advance();
        } while (first < groups.length);
        continue;
      }

      const data = content(block), role = block.role || "body";
      if (!data.value) continue;
      let start = 0, cuts;
      while (start < data.value.length) {
        const para = node(role === "heading" ? "h2" : "p", "ts66-text");
        para.dataset.role = role;
        const auto = role === "heading" && positive(block.em) ? clamp(468 * block.em / page.width, 16, 24) : (sizes[role] || sizes.body);
        style(para, block, auto, role === "heading");
        fill(para, data, start); mount(para);
        const h = () => Math.ceil(para.getBoundingClientRect().height);
        const line = parseFloat(getComputedStyle(para).lineHeight);
        if (y && (height - y < 2 * line || (role === "heading" && height - y < h() + 40))) {
          if (floor + h() + 40 <= height && part === 1) y = floor;
          else { advance(); layer.append(para); }
        }
        if (h() <= height-y) { commit(para); break; }
        // 仅超长段落需要试排。以字素为界二分，不切开代理对、附标或跨字符连结号。
        if (!cuts) {
          cuts = [];
          const segments = new Intl.Segmenter("zh", {granularity:"grapheme"}).segment(data.value);
          for (const {index} of segments) {
            if (index && !/[\u0361\u035c（《「『“‘]/u.test(data.value[index-1]) && !/[，。？！、；：）》」』”’]/u.test(data.value[index])) cuts.push(index);
          }
        }
        let lo = 0, hi = cuts.length - 1, end = start;
        while (lo <= hi) {
          const mid = (lo + hi) >> 1, pos = cuts[mid];
          if (pos <= start) { lo = mid + 1; continue; }
          fill(para, data, start, pos);
          if (h() <= height - y) { end = pos; lo = mid + 1; } else hi = mid - 1;
        }
        if (end === start && y) { para.remove(); advance(); continue; }
        if (end === start) end = cuts.find(n => n > start) || data.value.length;
        fill(para, data, start, end); commit(para); start = end;
        if (start < data.value.length) advance();
      }
    }
  }

  window.openTypeset66 = async function ({pages, title, notify} = {}) {
    const report = msg => { if (typeof notify === "function") notify(msg); };
    if (!Array.isArray(pages) || !pages.length || pages.some(p => !positive(p?.width) || !positive(p?.height) || !Array.isArray(p?.blocks))) {
      report("暂无可排版的页面，请检查原页尺寸和校订内容。"); return;
    }
    active?.dispose();
    const single = pages.length === 1, scope = single ? `当前页（第 ${pages[0].page} 页）` : `所选 ${pages.length} 页`;
    function make(tag, id, label) {
      const el = node(tag, "", label); el.id = "typeset66-" + id;
      if (tag === "button") el.type = "button";
      return el;
    }
    const dialog = node("dialog"); dialog.id = "typeset66";
    const host = make("div", "pages"); host.setAttribute("aria-hidden", "true");
    const bar = node("div", "ts66-bar"), tools = node("div", "ts66-tools");
    const heading = make("h2", "title", `排版预览 · ${scope}${title ? "　" + title : ""}`);
    heading.title = heading.textContent; dialog.setAttribute("aria-labelledby", heading.id);
    const print = make("button", "print", `打印${single ? "当前页" : "所选页"} / 另存 PDF`);
    print.className = "primary"; print.title = "在打印对话框中选择另存为 PDF 或 Microsoft Print to PDF";
    const close = make("button", "close", "关闭");
    const preview = make("div", "preview"), frame = node("div", "ts66-frame");
    preview.tabIndex = 0; preview.setAttribute("aria-label", "校订排版稿"); preview.append(frame);
    const status = make("div", "status", "正在排版…"); status.setAttribute("role", "status");
    const prev = make("button", "prev", "上一张"), next = make("button", "next", "下一张");
    const zoom = make("select", "zoom"); zoom.setAttribute("aria-label", "预览缩放");
    for (const [label, value] of [["适合宽度", "width"], ["整页", "page"], ["100%", "1"], ["125%", "1.25"], ["150%", "1.5"], ["200%", "2"]]) zoom.add(new Option(label, value));
    print.disabled = prev.disabled = next.disabled = zoom.disabled = true;
    bar.append(heading, print, close); tools.append(status, prev, next, zoom);
    dialog.append(bar, preview, tools); document.body.append(host, dialog);
    let index = 0;
    const warnings = new Set();
    function resize() {
      const sheet = frame.firstElementChild;
      if (!sheet) return;
      const pad = 2 * parseFloat(getComputedStyle(preview).paddingLeft);
      const fit = (preview.clientWidth - pad) / sheet.offsetWidth;
      const scale = Math.max(.05, Number(zoom.value) || (zoom.value === "page" ? Math.min(fit, (preview.clientHeight-pad) / sheet.offsetHeight) : Math.min(1,fit)));
      frame.style.width = Math.ceil(sheet.offsetWidth * scale) + "px";
      frame.style.height = Math.ceil(sheet.offsetHeight * scale) + "px";
      sheet.style.transform = `scale(${scale})`;
    }
    function show(i) {
      if (!dialog.open || i < 0 || i >= host.children.length) return;
      index = i;
      const paper = host.children[index], copy = paper.cloneNode(true);
      const images = paper.querySelectorAll("canvas");
      copy.querySelectorAll("canvas").forEach((el,j) => el.getContext("2d").drawImage(images[j],0,0));
      frame.replaceChildren(copy); resize(); preview.scrollTo(0,0);
      prev.disabled = !index; next.disabled = index === host.children.length - 1;
      const label = (single ? "当前页" : `原第 ${paper.dataset.page} 页`) + `　排版第 ${index+1} / ${host.children.length} 张`;
      status.textContent = label + (warnings.size ? "　" + [...warnings].join("；") : "");
      status.toggleAttribute("data-warning", !!warnings.size);
    }
    const observer = new ResizeObserver(resize);
    function dispose() {
      observer.disconnect();
      if (dialog.open) dialog.close();
      dialog.remove(); host.remove();
      if (active?.dialog === dialog) active = null;
    }
    active = {dialog, dispose};
    close.onclick = dispose; dialog.onclose = dispose;
    prev.onclick = () => show(index - 1); next.onclick = () => show(index + 1);
    zoom.onchange = resize;
    print.onclick = () => {
      try { window.print(); }
      catch { status.textContent = "无法打开系统打印，请检查 WebView2 和打印服务。"; report(status.textContent); }
    };
    dialog.onkeydown = event => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "p") {
        event.preventDefault(); print.click();
      } else if (event.target !== zoom && ["ArrowLeft","ArrowRight"].includes(event.key)) {
        event.preventDefault(); (event.key === "ArrowLeft" ? prev : next).click();
      }
    };
    try {
      dialog.showModal(); observer.observe(preview);
      await document.fonts.ready;
      for (const page of pages) {
        const image = await original(page);
        if (!dialog.open) return;
        compose(page, image, host, warnings);
      }
      if (!host.querySelector(".ts66-copy > *")) {
        status.textContent = [...warnings].join("；") || "本页没有可打印的校订内容。";
        report(status.textContent); return;
      }
      show(0); print.disabled = zoom.disabled = false; dialog.dataset.ready = "true";
      if (warnings.size) report([...warnings].join("；"));
      return dialog;
    } catch (error) {
      dispose(); report(error.message || "排版失败，请检查页面内容。");
    }
  };
})();
