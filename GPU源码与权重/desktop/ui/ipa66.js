// IPA 内容参考 XingheOCR 的记音指南，按校对用途重新分组、编注。
// International Phonetic Alphabet in IPA Kiel © 2026 International Phonetic Association。
// https://www.internationalphoneticassociation.org/IPAcharts/common_files/pdfs/pdfs_IPA_charts_E/IPA_Kiel.pdf
// 据表改编的音标数据沿用 CC BY-SA 4.0：https://creativecommons.org/licenses/by-sa/4.0/
(() => {
  "use strict";

  // 键值保留原始码位。空格仅用于分隔条目，不规范化组合串或上标。
  const labels = new Map();
  function entries(...pairs) {
    for (const [symbol, name] of pairs) labels.set(symbol, name);
    return pairs.map(([symbol]) => symbol);
  }
  const vowels = entries(
    ["i", "闭前不圆唇元音"], ["y", "闭前圆唇元音"], ["ɨ", "闭央不圆唇元音"], ["ʉ", "闭央圆唇元音"],
    ["ɯ", "闭后不圆唇元音"], ["u", "闭后圆唇元音"], ["ɪ", "次闭近前不圆唇元音"], ["ʏ", "次闭近前圆唇元音"], ["ʊ", "次闭近后圆唇元音"],
    ["e", "半闭前不圆唇元音"], ["ø", "半闭前圆唇元音"], ["ɘ", "半闭央不圆唇元音"], ["ɵ", "半闭央圆唇元音"],
    ["ɤ", "半闭后不圆唇元音"], ["o", "半闭后圆唇元音"], ["ə", "中央元音"], ["ɛ", "半开前不圆唇元音"], ["œ", "半开前圆唇元音"],
    ["ɜ", "半开央不圆唇元音"], ["ɞ", "半开央圆唇元音"], ["ʌ", "半开后不圆唇元音"], ["ɔ", "半开后圆唇元音"],
    ["æ", "次开前不圆唇元音"], ["ɐ", "次开央元音"], ["a", "开前不圆唇元音"], ["ɶ", "开前圆唇元音"], ["ɑ", "开后不圆唇元音"], ["ɒ", "开后圆唇元音"],
    ["ɚ", "卷舌 ə，单字"], ["ɝ", "卷舌 ɜ，单字"], ["ɿ", "舌尖前不圆唇元音"], ["ʅ", "舌尖后不圆唇元音"],
    ["ʮ", "舌尖前圆唇元音"], ["ʯ", "舌尖后圆唇元音"], ["ᴀ", "小型大写 A，方言习用"]
  );
  const consonants = entries(
    ["p", "清双唇塞音"], ["b", "浊双唇塞音"], ["t", "清齿龈塞音"], ["d", "浊齿龈塞音"], ["ʈ", "清卷舌塞音"], ["ɖ", "浊卷舌塞音"],
    ["c", "清硬腭塞音"], ["ɟ", "浊硬腭塞音"], ["k", "清软腭塞音"], ["ɡ", "浊软腭塞音，单层 ɡ"], ["q", "清小舌塞音"], ["ɢ", "浊小舌塞音"], ["ʔ", "喉塞音"],
    ["m", "双唇鼻音"], ["ɱ", "唇齿鼻音"], ["n", "齿龈鼻音"], ["ɳ", "卷舌鼻音"], ["ɲ", "硬腭鼻音"], ["ŋ", "软腭鼻音"], ["ɴ", "小舌鼻音"],
    ["ʙ", "双唇颤音"], ["r", "齿龈颤音"], ["ʀ", "小舌颤音"], ["ⱱ", "唇齿闪音"], ["ɾ", "齿龈拍音"], ["ɽ", "卷舌闪音"],
    ["ɸ", "清双唇擦音"], ["β", "浊双唇擦音"], ["f", "清唇齿擦音"], ["v", "浊唇齿擦音"], ["θ", "清齿擦音"], ["ð", "浊齿擦音"],
    ["s", "清齿龈擦音"], ["z", "浊齿龈擦音"], ["ʃ", "清龈后擦音"], ["ʒ", "浊龈后擦音"], ["ʂ", "清卷舌擦音"], ["ʐ", "浊卷舌擦音"],
    ["ɕ", "清龈腭擦音"], ["ʑ", "浊龈腭擦音"], ["ç", "清硬腭擦音"], ["ʝ", "浊硬腭擦音"], ["x", "清软腭擦音"], ["ɣ", "浊软腭擦音"],
    ["χ", "清小舌擦音"], ["ʁ", "浊小舌擦音"], ["ħ", "清咽擦音"], ["ʕ", "浊咽擦音或近音"], ["h", "清喉擦音"], ["ɦ", "浊喉擦音"],
    ["ɬ", "清齿龈边擦音"], ["ɮ", "浊齿龈边擦音"], ["ʋ", "唇齿近音"], ["ɹ", "齿龈近音"], ["ɻ", "卷舌近音"], ["j", "硬腭近音"], ["ɰ", "软腭近音"],
    ["l", "齿龈边近音"], ["ɭ", "卷舌边近音"], ["ʎ", "硬腭边近音"], ["ʟ", "软腭边近音"], ["ʍ", "清唇软腭擦音"], ["w", "浊唇软腭近音"], ["ɥ", "浊唇硬腭近音"],
    ["ɺ", "齿龈边闪音"], ["ɧ", "ʃ 与 x 同时发出的清擦音"], ["ʜ", "清会厌擦音"], ["ʢ", "浊会厌擦音或近音"], ["ʡ", "会厌塞音"],
    ["ʘ", "双唇搭嘴音"], ["ǀ", "齿搭嘴音"], ["ǃ", "齿龈搭嘴音"], ["ǂ", "腭龈搭嘴音"], ["ǁ", "齿龈边搭嘴音"],
    ["ɓ", "双唇内爆音"], ["ɗ", "齿龈内爆音"], ["ʄ", "硬腭内爆音"], ["ɠ", "软腭内爆音"], ["ʛ", "小舌内爆音"],
    ["ȵ", "卷尾 n"], ["ȴ", "卷尾 l"], ["ȶ", "卷尾 t"], ["ȡ", "卷尾 d"], ["g", "浊软腭塞音，普通 g"]
  );
  const marks = entries(
    ["̃", "鼻化，如 ã"], ["̩", "成音节，如 m̩"], ["̍", "成音节，上置，如 ŋ̍"], ["̯", "非音节性，如 i̯"], ["̑", "非音节性，上置"],
    ["̥", "清化，下置，如 n̥"], ["̊", "清化，上置，如 ŋ̊"], ["̬", "浊化"], ["̤", "气声"], ["̰", "嘎裂声"], ["̚", "无可闻除阻，如 k̚"],
    ["͡", "上连音符，插在两音之间，如 t͡s"], ["͜", "下连音符，插在两音之间，如 t͜s"], ["ʰ", "送气"], ["ʱ", "浊送气"], ["ʼ", "挤喉音标记"],
    ["ʷ", "唇化"], ["ʲ", "腭化"], ["ˠ", "软腭化"], ["ˤ", "咽化"], ["̴", "软腭化或咽化"], ["˞", "儿化钩"], ["ⁿ", "鼻腔除阻"], ["ˡ", "舌边除阻"],
    ["̹", "更圆唇"], ["̜", "少圆唇"], ["̼", "舌唇音"], ["̪", "齿音"], ["̺", "舌尖音"], ["̻", "舌叶音"], ["̟", "前移"], ["̠", "后移"], ["̈", "央化"],
    ["̽", "向中央元音靠拢"], ["̝", "抬高"], ["̞", "降低"], ["̘", "舌根前移"], ["̙", "舌根后缩"], ["͘", "右上点，如 o͘"],
    ["ˈ", "主重音，置于音节前"], ["ˌ", "次重音，置于音节前"], ["ː", "长音"], ["ˑ", "半长音"], ["̆", "超短音"], ["|", "音步界"], ["‖", "语调组界"], [".", "音节界"], ["‿", "连读"]
  );
  // 五度由低至高编码；左右杆都按读音顺序连写。
  function tones(alphabet, name) {
    return entries(..."1 2 3 4 5 55 35 214 51 21 33 53 24 31 13 11 44 22 15 342".split(" ").map(value =>
      [Array.from(value, digit => alphabet[Number(digit) - 1]).join(""), `${name} ${value}`]));
  }
  const pitch = [
    ...tones("˩˨˧˦˥", "右杆调符"), ...tones("¹²³⁴⁵", "上标调值"),
    ...entries(["⁰", "上标 0，轻声等"], ["·", "中点，轻声等"], ["̋", "极高调"], ["́", "高调"], ["̄", "中调"], ["̀", "低调"], ["̏", "极低调"],
      ["̌", "升调"], ["̂", "降调"], ["᷄", "高升调"], ["᷅", "低升调"], ["᷈", "升降调"], ["ꜛ", "升阶"], ["ꜜ", "降阶"], ["↗", "整体上扬"], ["↘", "整体下降"]),
    ...tones("꜖꜕꜔꜓꜒", "左杆调符"), ...tones("12345", "普通调值")
  ];
  const combinations = entries(
    ["t͡s", "齿龈塞擦音"], ["t͡sʰ", "送气齿龈塞擦音"], ["d͡z", "浊齿龈塞擦音"], ["t͡ɕ", "龈腭塞擦音"], ["t͡ɕʰ", "送气龈腭塞擦音"], ["d͡ʑ", "浊龈腭塞擦音"],
    ["ʈ͡ʂ", "卷舌塞擦音"], ["ʈ͡ʂʰ", "送气卷舌塞擦音"], ["ɖ͡ʐ", "浊卷舌塞擦音"], ["t͡ʃ", "龈后塞擦音"], ["d͡ʒ", "浊龈后塞擦音"], ["t͜s", "下连齿龈塞擦音"],
    ["ts", "齿龈塞擦音，分写"], ["tsʰ", "送气 ts"], ["tɕ", "龈腭塞擦音，分写"], ["tɕʰ", "送气 tɕ"], ["tʂ", "舌尖后塞擦音，分写"], ["tʂʰ", "送气 tʂ"],
    ["ʦ", "ts 合字"], ["ʣ", "dz 合字"], ["ʧ", "tʃ 合字"], ["ʤ", "dʒ 合字"], ["ʨ", "tɕ 合字"], ["ʥ", "dʑ 合字"],
    ["pʰ", "送气 p"], ["tʰ", "送气 t"], ["kʰ", "送气 k"], ["pʼ", "挤喉 p"], ["tʼ", "挤喉 t"], ["kʼ", "挤喉 k"], ["sʼ", "挤喉 s"],
    ["p̚", "无可闻除阻 p"], ["t̚", "无可闻除阻 t"], ["k̚", "无可闻除阻 k"], ["m̩", "成音节 m"], ["n̩", "成音节 n"], ["ŋ̍", "成音节 ŋ，上置"], ["ŋ̩", "成音节 ŋ，下置"],
    ["n̥", "清化 n"], ["ŋ̊", "清化 ŋ"], ["ã", "鼻化 a"], ["ɑ̃", "鼻化 ɑ"], ["ɛ̃", "鼻化 ɛ"], ["ɔ̃", "鼻化 ɔ"], ["ə̃", "鼻化 ə"], ["ə˞", "卷舌 ə，分写"], ["ɜ˞", "卷舌 ɜ，分写"], ["ə̃˞", "鼻化并卷舌的 ə"]
  );
  entries(["′", "旧式送气斜撇"], ["‘", "传统送气左单引号"], ["*", "星号，用于拟构或不合语法的形式"]);
  const quick = "ə ɛ ɑ ɔ ɤ ŋ ɕ ʂ ʔ ʰ ′ * ̃ ː ²¹⁴".split(" ");
  const common = [...quick,"‘", ..."ɪ ʊ æ ɐ ɯ ɚ ɿ ʅ ɲ ȵ ʑ ʐ ɡ ʃ ʒ ʦ ʨ tɕ tɕʰ ̩ ̥ ̚ ͡ ˞ ˈ ˌ ˥ ˦ ˧ ˨ ˩ ⁵⁵ ³⁵ ⁵¹".split(" "),
    ...entries(["[", "语音转写左括号"], ["]", "语音转写右括号"], ["/", "音位转写斜线"])];
  const groups = { 常用: common, 元音: vowels, 辅音: consonants, 附标: marks, 声调: pitch, 组合: combinations };
  const tips = {
    常用: "先在校对区定位，再点选音标。方向键选符号，回车插入。",
    附标: "附标放在基字后，连音符放在两音之间。虚线圈不写入。",
    声调: "1 最低，5 最高。按读音顺序连写，左右杆顺序相同。",
    组合: "点一次插入整组。合字、分写或加连音符，请按原书选择。",
    最近: "仅保留本次打开工作台后插入的音标。"
  };
  let count = 0;

  window.mountIpa66 = function mountIpa66({ host, insert, notify }) {
    const doc = host.ownerDocument;
    const id = `ipa66-${++count}`;
    let current = "常用", recent = [];
    function make(tag, cls, text = "") {
      const node = doc.createElement(tag);
      node.className = `ipa66-${cls}`;
      node.textContent = text;
      if (tag === "button") node.type = "button";
      return node;
    }
    function toolbar(cls, label) {
      const bar = make("div", cls);
      bar.setAttribute("role", "toolbar");
      bar.setAttribute("aria-label", label);
      return bar;
    }
    const root = make("div", "root");
    root.setAttribute("role", "group");
    root.setAttribute("aria-label", "国际音标辅助输入");
    const header = make("div", "header");
    const toggle = make("button", "toggle");
    const strip = toolbar("strip", "常用音标");
    const tabs = toolbar("tabs", "音标分类");
    const list = toolbar("list", "常用");
    const hint = make("div", "hint");
    tabs.id = `${id}-tabs`;
    list.id = `${id}-list`;
    toggle.setAttribute("aria-controls", `${tabs.id} ${list.id}`);
    header.append(toggle, strip, tabs);
    root.append(header, list, hint);

    function help() {
      hint.textContent = list.hidden ? "在校对区定位后，点选音标插入" : tips[current] || tips.常用;
    }
    function key(symbol, index) {
      // 展示用虚线圈只存在于按钮文字中，回调和最近项均使用原串。
      const mark = /^\p{M}/u.test(symbol);
      const tie = symbol === "͡" || symbol === "͜";
      const face = mark ? `◌${symbol}${tie ? "◌" : ""}` : symbol;
      const codes = Array.from(symbol, ch => "U+" + ch.codePointAt(0).toString(16).toUpperCase().padStart(4, "0"));
      const button = make("button", "key", face);
      button.tabIndex = index ? -1 : 0;
      button.title = `${labels.get(symbol)} · ${codes.join(" ")}${mark ? " · 虚线圈不写入" : ""}`;
      button.setAttribute("aria-label", `插入 ${face}，${button.title}`);
      button.onfocus = button.onmouseenter = () => { hint.textContent = button.title; };
      button.onblur = button.onmouseleave = help;
      button.onclick = () => {
        if (!insert(symbol)) {
          notify("请先在校对区点选要插入音标的位置。");
          return;
        }
        // 重新打开“最近”时才刷新顺序，避免连续点击时按键换位。
        recent = [symbol, ...recent.filter(item => item !== symbol)].slice(0, 32);
        hint.textContent = `已插入 ${face} · ${labels.get(symbol)}`;
      };
      return button;
    }
    function select(name) {
      current = name;
      for (const tab of tabs.children) {
        const active = tab.textContent === name;
        tab.setAttribute("aria-pressed", String(active));
        tab.tabIndex = active ? 0 : -1;
      }
      list.setAttribute("aria-label", `${name}音标`);
      const items = name === "最近" ? recent : groups[name];
      list.replaceChildren(...items.map(key));
      if (!items.length) list.append(make("span", "empty", "插入过的音标会出现在这里。"));
      list.scrollTop = 0;
      help();
    }
    function expand(open) {
      root.classList.toggle("ipa66-open", open);
      toggle.textContent = open ? "IPA 收起" : "IPA 展开";
      toggle.setAttribute("aria-expanded", String(open));
      toggle.title = open ? "收起音标分类（Esc）" : "展开音标分类";
      strip.hidden = open;
      tabs.hidden = list.hidden = !open;
      if (open) select(current);
      else help();
    }
    for (const name of [...Object.keys(groups), "最近"]) {
      const tab = make("button", "tab", name);
      tab.onclick = () => select(name);
      tabs.append(tab);
    }
    strip.append(...quick.map(key));
    toggle.onclick = () => expand(list.hidden);
    // 按下时不转移校对光标；只由原生 click 触发插入，避免回车或空格重复写入。
    function keepFocus(event) {
      if (event.button === 0 && event.target.tagName === "BUTTON") event.preventDefault();
    }
    root.addEventListener("pointerdown", keepFocus);
    root.addEventListener("mousedown", keepFocus);
    root.addEventListener("keydown", event => {
      const { target, key } = event;
      // 工作台的左右键会翻页，面板中的方向键只用于选键。
      if (key.startsWith("Arrow")) event.stopPropagation();
      if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing) return;
      if (key === "Escape" && !list.hidden) {
        event.preventDefault();
        event.stopPropagation();
        expand(false);
        toggle.focus();
        return;
      }
      if (target.tagName !== "BUTTON" || target === toggle) return;
      const bar = target.parentElement;
      const buttons = Array.from(bar.children);
      const i = buttons.indexOf(target);
      let next;
      if (key === "Home") next = buttons[0];
      else if (key === "End") next = buttons.at(-1);
      else if (key === "ArrowLeft") next = buttons.at(i - 1);
      else if (key === "ArrowRight") next = buttons[(i + 1) % buttons.length];
      else if (key === "ArrowDown" && bar === tabs) next = list.querySelector('button[tabindex="0"]');
      else if (bar === list && (key === "ArrowDown" || key === "ArrowUp")) {
        // 不等宽组合键换行后，选相邻行中横向距离最近的键。
        const down = key === "ArrowDown";
        const order = down ? buttons.slice(i + 1) : buttons.slice(0, i).reverse();
        for (const item of order) {
          if (item.offsetTop === target.offsetTop) continue;
          if (next && item.offsetTop !== next.offsetTop) break;
          if (!next || Math.abs(item.offsetLeft - target.offsetLeft) < Math.abs(next.offsetLeft - target.offsetLeft)) next = item;
        }
        if (!next && !down) next = tabs.querySelector('[aria-pressed="true"]');
      } else return;
      event.preventDefault();
      if (!next) return;
      if (bar === tabs && next.parentElement === tabs && next !== target) select(next.textContent);
      else if (next.parentElement === bar) {
        target.tabIndex = -1;
        next.tabIndex = 0;
      }
      next.focus();
    });
    expand(false);
    host.replaceChildren(root);
  };
})();
