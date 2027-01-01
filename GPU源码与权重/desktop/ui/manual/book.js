"use strict";
// Shared by the standalone page and the native dialog. It only receives a topic key.
const Handbook68 = (() => {
  const sections = {
    "start": "首次使用与导入",
    "scan": "识别方式与选页",
    "fix": "识别问题排查",
    "proof": "逐页校对与文字框",
    "grid": "表格与词表",
    "ipa": "音标与符号",
    "save": "保存与导出",
    "tools": "截图与码图",
    "prefs": "记录与设置"
  };
  const articles = [...guideScan68, ...guideProof68, ...guideExtras68];
  const byId = new Map(articles.map(a => [a.id, a]));
  const pictures = {
    first: ["添加文件","选择识别方式","填写文档页码","开始识别"],
    area: ["在预览中拖框","或填百分比后点添加","移除全部","应用"],
    symbols: ["选择送气记号","勾选星号、调值或拼音","完成"],
    move: ["选中原有文字行","拖动移动手柄","拖动缩放手柄"],
    cells: ["选中单元格","行列操作","插入单元格","拆分文字选项","整行或整列操作"],
    keyboard: ["展开或收起 IPA","按分类查找","点选音标","查看名称与码位"],
    word: ["单击 Word","只导出原稿","含校订导出"],
  };
  const quick = [
    ["mode", "扫描件和电子书，怎么选识别方式"], ["pages", "只识别指定的几页"],
    ["move", "移动或缩放已有文字框"], ["symbols", "设置送气撇、星号与调值"],
    ["cells", "编辑表格或插入单元格"], ["word", "把校订结果导出为 Word"]
  ];
  const questions = [
    ["retry", "文件被跳过，怎么重新识别？"], ["quality", "小字模糊、漏字怎么办？"],
    ["borderless", "无框词表没分成列怎么办？"], ["check", "自动改了哪些符号？"],
    ["pdf", "为什么 PDF 里没有我的修改？"], ["history", "上次改到一半，在哪里继续？"]
  ];
  const shortcuts = {
    work: ["文档识别", ["folder", "area", "capture"]],
    review: ["正在校对", ["compare", "keyboard", "draft"]],
    clip: ["截图识别", ["capture", "paste", "keys"]],
    codes: ["码图", ["decode", "encode"]],
    history: ["识别记录", ["history", "output", "conflict"]],
    settings: ["设置", ["theme", "keys", "updates"]],
    file: ["更多操作", ["capture", "keyboard", "keys"]]
  };
  const icons = {
    list: "M3 6h18M3 12h18M3 18h18", close: "m6 6 12 12M6 18 18 6",
    search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0zm-2 5.5 5 5",
    zoom: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0zm-2 5.5 5 5M7 10.5h7M10.5 7v7",
    home: "M3 10 12 3l9 7M5 9v12h5v-7h4v7h5V9",
    start: "M2 5h8l2 3h10v12H2zM12 11v6m-3-3h6",
    scan: "M3 8V4h5m8 0h5v4M3 16v4h5m8 0h5v-4M2 12h20M8 8h8m-8 8h6",
    proof: "M13 5H4v16h16V11M9 12l9-9 3 3-9 9-4 1Z",
    grid: "M3 4h18v16H3zM3 9h18M3 14.5h18M10 9v11",
    ipa: "M3 6v12m4-8v4m5-11v18m5-14v10m4-8v6",
    save: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
    tools: "M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5M9 9h6v6H9z",
    prefs: "M3 12a9 9 0 1 0 2-6L3 8m0-5v5h5m4-1v6l4 2",
    fix: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0zM9 9a3 3 0 1 1 5 2.2c-1.6 1-2 1.1-2 2.8m0 3v.1",
    right: "m9 5 7 7-7 7", back: "m10 5-7 7 7 7M3 12h18", next: "M3 12h18m-7-7 7 7-7 7",
    common: "M12 2l2.8 6.7L22 9.5l-5.5 4.9 1.5 7.1-6-3.8-6 3.8 1.5-7.1L2 9.5l7.2-.8z"
  };
  function symbol(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    for (const [k,v] of Object.entries({stroke:"currentColor",fill:"none","stroke-width":1.8,"stroke-linejoin":"round","stroke-linecap":"round"})) p.setAttribute(k,v);
    p.setAttribute("d", icons[name]); svg.append(p); return svg;
  }
  function el(tag, name, ...children) {
    const n = document.createElement(tag);
    if (name) n.className = name;
    n.append(...children); return n;
  }
  function button(label, click, cls = "") {
    const b = el("button", cls, label); b.type = "button"; b.onclick = click; return b;
  }
  // Keep the text (and user input) out of HTML. Only mark quoted control names.
  function instruction(text) {
    const blocks = text.split(/(「[^」]+」)/g);
    return blocks.map((s, i) => i % 2 ? el("strong", "", s) : s);
  }
  const aliases = {
    first: "使用方法 怎么用 新手 第一次 上手 教程", files: "加文件 怎么打开 文件格式 拖拽",
    pages: "只识别几页 指定页码 选页 跳页 从第几页开始 部分页码 页数",
    mode: "扫描件识别 电子版 扫描件 有文字层 双层 混合模式 可复制", area: "去掉页眉页脚 装订线 屏蔽 排除 区域 屏蔽水印",
    retry: "重跑 重识别 重新扫描 跳过 重新开始", empty: "结果空白 没有字 识别不出来 没有文字 局部没识别",
    compare: "手动校对 文字对照 逐页校对 图文对照", style: "调节字号 修改字体 修改字号 设置字体 改字体 放大字号 字体大小 调整字体 文字太大 超框 文字溢出 统一字号 改大小",
    quality: "识别不准 辨认不清 乱码 模糊 错字 分不清 糊", stuck: "卡住了 没反应 识别失败 按钮灰色",
    keyboard: "录入音标 音标怎么打 软腭鼻音 ŋ 音标键盘 国际音标 输入法 插入符号", check: "误改 改错 还原符号 复核记录 自动修改",
    symbols: "送气符 送气撇 非标准斜撇 星标 * ′ ‘ ʰ", marks: "叠加 符号上下 鼻化 附加符号",
    tones: "补调 调号 数字上标 五度调值 轻声 汉语拼音", move: "找不到手柄 手柄在哪 移动文字框 缩放文字框 拖动文字框 调整文字框大小 F2 Shift+F2 拖拽 拖动 调整框 文字框大小 手柄 移动框 位置",
    cells: "改单元格 增加表格 表格编辑 修改表格 插入单元格 右侧插入单元格 下方插入单元格 拆分单元格 拆分文字 将光标后的文字移到新格 新格", "grid-edit": "合并单元格 拆分单元格 插入单元格 右侧插入单元格 下方插入单元格 拆分文字 单元格太小 无法继续拆分 表格错位 行列错位 删列 加行",
    borderless: "无边框表格 不分列 列错位 无框表格 没识别成表格",
    word: "导出带校订的Word 导出含校订的Word 导出修改后的Word 转Word 文档转Word 导出word 转成word doc docx 可编辑文档 表格变成文字 Word没有修改",
    pdf: "制作双层PDF 生成双层PDF 可检索pdf 双层pdf 文字层 原件 原图 导出pdf pdf没改 PDF没有修改",
    print: "校订pdf 含校订pdf 修改后的pdf 修改后导出pdf 打印pdf 校订版pdf",
    output: "保存在哪 保存到哪里 保存在哪里 结果保存在哪 文件在哪 保存位置 存在哪 在哪里 文件夹 找不到结果", draft: "Ctrl+S 保存修改 存档 自动保存",
    history: "续改 历史记录 在哪找 重新打开 接着改 继续编辑", conflict: "无法保存 版本冲突 保存不了",
    keys: "快捷键一览 热键 组合键 F1 Ctrl+K", capture: "截屏 截图 快捷键", paste: "粘帖 贴图 剪切板",
    tray: "关不掉 关闭 窗口消失 退出后台", theme: "深色 暗色 白天 黑夜 护眼", updates: "不想联网 关闭联网 断网 联网 离线 隐私 自动更新"
  };
  const fold = s => s.normalize("NFC").toLowerCase().replace(/[！-～]/g,c => String.fromCharCode(c.charCodeAt(0)-65248)).replace(/\s+/gu, "");
  const entries = articles.map(a => ({a, fields: [a.title, aliases[a.id] || "", a.keywords, a.path, sections[a.group], ...a.steps, a.tip || ""].map(fold)}));
  const segmenter = typeof Intl.Segmenter === "function" ? new Intl.Segmenter("zh", {granularity:"word"}) : null;
  function search(query) {
    const q = fold(query); if (!q) return [];
    // Split a spoken question into meaningful units, keeping key combinations intact.
    const simple = query.replace(/怎么做|如何|请问|怎样|怎么办|怎么|为什么|我想|可以|哪些|一个|什么|[了呢吗啊把将？?，,。]/g," ").trim();
    const parts = simple.replace(/找不到|变成|转换成|转为|带上|[的成在]/g," ").split(/\s+/u).map(fold).filter(Boolean);
    const words = parts.flatMap(part => {
      if (!segmenter || /[+*]/.test(part)) return [part];
      const pieces = [...segmenter.segment(part)].filter(x => x.isWordLike).map(x => x.segment);
      return pieces.length ? pieces : [part];
    });
    const score = (fields, term) => {
      const i = fields.findIndex(f => f.includes(term));
      return i < 0 ? 0 : ([100, 84, 65, 50, 37][i] || 18);
    };
    function rankAll(terms) {
      const rows = [];
      for (const {a, fields} of entries) {
        const scores = terms.map(term => score(fields,term));
        if (!scores.length || scores.includes(0)) continue;
        const rank = scores.reduce((s,n) => s+n,0) + (fields[0] === q ? 500 : 0);
        rows.push({a,rank});
      }
      return rows.sort((a,b) => b.rank - a.rank).map(row => row.a);
    }
    const exact = rankAll([q]);
    if (exact.length) return exact;
    const short = fold(simple), phrase = short && short !== q ? rankAll([short]) : [];
    if (phrase.length) return phrase;
    const spaced = rankAll(parts);
    return spaced.length ? spaced : rankAll(words);
  }
  function excerpt(a, query) {
    const texts = [a.path, ...a.steps, a.tip || ""];
    const found = texts.find(t => fold(t).includes(fold(query)));
    return found || a.path;
  }
  function highlighted(text, query) {
    const at = text.toLowerCase().indexOf(query.toLowerCase());
    if (at < 0) return [text];
    return [text.slice(0,at), el("mark", "", text.slice(at, at+query.length)), text.slice(at+query.length)];
  }

  function mount(book, close) {
    const get = id => book.querySelector("#" + id);
    const query = get("query"), reading = get("reading"), rail = get("rail");
    const viewer = get("enlarge"), pan = viewer.querySelector(".pan"), image = pan.querySelector("img");
    const parents = new Map(), links = new Map(), trail = [];
    let current = {id:"home"}, context = "file";
    const showMenu = open => {
      book.classList.toggle("menu", open);
      get("contents").setAttribute("aria-expanded", String(open));
    };
    function setChapter(group, open) {
      const [heading, content] = parents.get(group);
      heading.setAttribute("aria-expanded", String(open)); content.hidden = !open;
      get("expand").textContent = [...parents.values()].every(([,c]) => !c.hidden) ? "全部收起" : "全部展开";
    }
    function topic(id, title, cls = "") {
      const b = button(title || byId.get(id).title, () => go({id}), cls);
      b.dataset.topic = id; return b;
    }
    for (const n of book.querySelectorAll("[data-symbol]")) n.prepend(symbol(n.dataset.symbol));
    for (const [group, label] of Object.entries(sections)) {
      const content = el("div", "chapter"); content.id = "topics-" + group; content.hidden = true;
      const heading = button(label, () => setChapter(group, content.hidden), "group");
      heading.prepend(symbol(group)); heading.append(symbol("right"));
      heading.setAttribute("aria-controls", content.id); heading.setAttribute("aria-expanded", "false");
      for (const a of articles.filter(a => a.group === group)) {
        const link = topic(a.id); content.append(link); links.set(a.id, link);
      }
      parents.set(group, [heading, content]); get("groups").append(heading, content);
    }
    get("expand").onclick = () => {
      const open = [...parents.values()].some(([,c]) => c.hidden);
      for (const key of parents.keys()) setChapter(key, open);
    };
    get("contents").onclick = () => showMenu(!book.classList.contains("menu"));
    get("home").onclick = get("cover").onclick = () => go({id:"home"});
    get("exit").hidden = !close; get("exit").onclick = close;
    function contextLinks() {
      const bar = book.querySelector(".context");
      if (!bar) return;
      const [label, ids] = shortcuts[context] || shortcuts.file;
      bar.replaceChildren(label + "：", ...ids.map(id => topic(id)));
    }
    function home(page) {
      const open = topic("first", "查看分步图解", "read"); open.append(symbol("next"));
      const intro = el("div", "", el("h1", "", "从识别一页文档开始"),
        el("p", "", "添加文件，选一页试读，再校对并导出。"), open);
      const feature = el("section", "feature", intro, get("lead-art").content.cloneNode(true));
      const shelf = el("div", "shelf");
      for (const [icon,title,rows] of [["common","常用操作",quick], ["fix","常见问题",questions]]) {
        const section = el("section", "", el("h2", "", symbol(icon), title));
        for (const [id,label] of rows) {
          const row = topic(id, label, "line"); row.append(symbol("right")); section.append(row);
        }
        shelf.append(section);
      }
      page.append(feature, shelf, el("div", "context")); contextLinks();
    }
    function crumbs(page, group) {
      const bar = el("div", "crumbs");
      if (trail.length) {
        const dest = trail.at(-1), back = button(dest.q ? "返回搜索结果" : "返回", previous, "back");
        back.prepend(symbol("back")); bar.append(back);
      }
      bar.append(button("教程首页", () => go({id:"home"})), symbol("right"), group); page.append(bar);
    }
    function scale(large) {
      pan.classList.toggle("larger", large); pan.scrollTo(0,0);
      const toggle = get("scale-image"); toggle.replaceChildren(symbol("zoom"),large ? "适合窗口" : "放大细看");
      toggle.setAttribute("aria-label", large ? "适合窗口" : "放大细看");
    }
    get("scale-image").onclick = image.onclick = () => scale(!pan.classList.contains("larger"));
    get("close-image").onclick = () => viewer.close();
    function illustrate(a, lesson, path) {
      const labels = pictures[a.id], legend = el("figcaption", "legend");
      const img = el("img"); img.src = "manual/" + a.id + ".png";
      img.alt = a.title + "操作图：" + labels.map((t,i) => (i+1) + " " + t).join("；");
      labels.forEach((s,i) => legend.append(el("span", "", el("b", "num", i+1), s)));
      const btn = button(img, () => {
        viewer.querySelector("b").textContent = a.title; image.src = img.src; image.alt = img.alt;
        viewer.querySelector(".legend").replaceChildren(...legend.cloneNode(true).children);
        viewer.showModal(); scale(false);
      });
      const zoom = button("查看大图", () => btn.click(), "zoom");
      zoom.prepend(symbol("zoom"));
      zoom.setAttribute("aria-label", "放大查看操作图"); path.append(zoom);
      btn.setAttribute("aria-label", "放大操作图：" + a.title);
      lesson.append(el("figure", "", btn, legend));
      if (["first", "symbols"].includes(a.id)) lesson.classList.add("portrait");
    }
    function article(page, a) {
      crumbs(page, sections[a.group]);
      const steps = el("ol");
      for (const step of a.steps) steps.append(el("li", "", ...instruction(step)));
      const text = el("div", "", steps);
      if (a.tip) text.append(el("p", "advice", el("b", "", "提示"), ...instruction(a.tip)));
      const lesson = el("div", "lesson", text);
      const path = el("div", "path", el("span", "", a.path));
      if (pictures[a.id]) illustrate(a, lesson, path);
      const related = el("div", "related", el("h2", "", "相关操作"));
      for (const id of a.related) {
        const b = topic(id); b.append(symbol("right")); related.append(b);
      }
      page.append(el("h1", "", a.title), path, lesson, related);
    }
    function matches(page, q) {
      const rows = search(q); crumbs(page, "搜索");
      page.append(el("h1", "", rows.length ? `找到 ${rows.length} 篇教程` : "没有找到相关教程"));
      if (!rows.length) {
        const empty = el("div", "empty", el("p", "", "试试更短的词，比如“页码”“送气”“表格”或“Word”。也可以直接选择下面的操作。"));
        for (const id of ["first", "keys", "retry", "draft"]) empty.append(topic(id, null, "line"));
        page.append(empty); return;
      }
      const list = el("div", "matches");
      for (const a of rows) {
        const title = el("b", "", ...highlighted(a.title, q));
        const detail = el("span", "excerpt", ...highlighted(excerpt(a, q), q));
        const hit = topic(a.id, el("span", "", el("small", "", sections[a.group]), title, detail), "hit");
        hit.append(symbol("right")); list.append(hit);
      }
      page.append(list);
    }
    function render(focus = true) {
      const {id, q} = current, a = byId.get(id); showMenu(false);
      if (!q) query.value = ""; else if (query.value.trim() !== q) query.value = q;
      get("clear-query").hidden = !q; book.querySelector("kbd").hidden = !!q;
      rail.querySelector("[aria-current]")?.removeAttribute("aria-current");
      for (const [group, [heading]] of parents) heading.classList.toggle("chosen", a?.group === group);
      if (a) {
        const link = links.get(id); setChapter(a.group, true);
        link.setAttribute("aria-current", "page"); link.scrollIntoView({block:"nearest"});
      } else if (!q) get("home").setAttribute("aria-current", "page");
      const page = el("div", "page"); reading.replaceChildren(page);
      if (q) matches(page, q); else if (a) article(page, a); else home(page);
      const h1 = page.querySelector("h1"); h1.tabIndex = -1;
      get("status").textContent = h1.textContent;
      if (focus) {
        const prior = current.focus && page.querySelector(`[data-topic="${current.focus}"]`);
        (prior || h1).focus({preventScroll:true});
      }
      reading.scrollTop = current.y || 0;
    }
    function go(next) {
      if (next.id === "home") {
        trail.length = 0; rail.scrollTop = 0;
        for (const group of parents.keys()) setChapter(group, false);
      } else if (next.id !== current.id) {
        current.y = reading.scrollTop; current.focus = book.getRootNode().activeElement?.dataset.topic;
        trail.push(current); if (trail.length > 60) trail.shift();
      }
      current = next; render(!next.q);
    }
    function previous(focus = true) {
      current = trail.pop() || {id:"home"}; render(focus);
    }
    function filter() {
      const q = query.value.trim();
      if (q) go({id:"results", q}); else if (current.q) previous(false);
    }
    function find() {showMenu(false); query.focus({preventScroll:true}); query.select();}
    get("clear-query").onclick = () => {query.value = ""; filter(); find()};
    query.addEventListener("input", e => {if (!e.isComposing) filter()});
    query.addEventListener("compositionend", filter);
    book.addEventListener("keydown", e => {
      if (e.isComposing || viewer.open) return;
      const k = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey;
      if ((mod && ["k", "f"].includes(k)) || (k === "/" && e.target !== query)) {
        e.preventDefault(); find();
      } else if (e.altKey && k === "arrowleft") {
        e.preventDefault(); previous();
      } else if (k === "escape" && book.classList.contains("menu")) {
        e.preventDefault(); showMenu(false); get("contents").focus();
      } else if (k === "escape" && !close && current.q) {
        e.preventDefault(); previous();
      } else if (e.target === query && current.q && (k === "enter" || k === "arrowdown")) {
        e.preventDefault(); const first = reading.querySelector(".hit");
        if (k === "enter") first?.click(); else first?.focus();
      }
    });
    render(false);
    return {
      open(key) {context = key; contextLinks(); find()},
      dismiss() {if (viewer.open) viewer.close(); else close?.()},
      setNight(dark) {book.classList.toggle("night", dark)}
    };
  }
  return {mount};
})();

if (document.getElementById("handbook")) {
  const reader = Handbook68.mount(document.getElementById("handbook"));
  const theme = matchMedia("(prefers-color-scheme: dark)");
  reader.setNight(theme.matches); theme.addEventListener("change", () => reader.setNight(theme.matches));
}
