"use strict";
// 文稿只保存 name；label 仅用于菜单，family 给预览、测量与打印共用。
// 中文缺字先试同风格系统字，再试日文；音标整段用 Doulos SIL 可保留组合定位。
window.editorFonts66 = [
  {"name":"宋体", "label":"宋体（内置）", "family":"'FandolSong', 'Doulos SIL', 'SimSun', '宋体', 'SimSun-ExtB', 'Noto Sans JP', serif"},
  {"name":"黑体", "label":"黑体（内置）", "family":"'FandolHei', 'Doulos SIL', 'SimHei', '黑体', 'Microsoft YaHei', 'Noto Sans JP', sans-serif"},
  {"name":"楷体", "label":"楷体（内置）", "family":"'FandolKai', 'Doulos SIL', 'KaiTi', '楷体', 'STKaiti', 'SimSun', 'FandolSong', 'Noto Sans JP', serif"},
  {"name":"仿宋", "label":"仿宋（内置）", "family":"'FandolFang', 'Doulos SIL', 'FangSong', '仿宋', 'STFangsong', 'SimSun', 'FandolSong', 'Noto Sans JP', serif"},
  {"name":"Doulos SIL", "label":"Doulos SIL（内置·音标）", "family":"'Doulos SIL', 'FandolSong', 'SimSun', 'SimSun-ExtB', 'Noto Sans JP', serif"},
  {"name":"Noto Sans JP", "label":"Noto Sans JP（内置·日文）", "family":"'Noto Sans JP', 'Doulos SIL', 'FandolHei', 'Microsoft YaHei', sans-serif"},
  {"name":"微软雅黑", "label":"微软雅黑（系统）", "family":"'Microsoft YaHei', '微软雅黑', 'FandolHei', 'Doulos SIL', 'Noto Sans JP', sans-serif"},
  {"name":"Arial", "label":"Arial（系统）", "family":"'Arial', 'Doulos SIL', 'FandolHei', 'Microsoft YaHei', 'Noto Sans JP', sans-serif"},
  {"name":"Times New Roman", "label":"Times New Roman（系统）", "family":"'Times New Roman', 'Doulos SIL', 'FandolSong', 'SimSun', 'Noto Sans JP', serif"},
  {"name":"Cambria", "label":"Cambria（系统）", "family":"'Cambria', 'Doulos SIL', 'FandolSong', 'SimSun', 'Noto Sans JP', serif"},
  {"name":"Charis SIL", "label":"Charis SIL（系统）", "family":"'Charis SIL', 'Doulos SIL', 'FandolSong', 'SimSun', 'Noto Sans JP', serif"},
  {"name":"Consolas", "label":"Consolas（系统）", "family":"'Consolas', 'Doulos SIL', 'FandolHei', 'Microsoft YaHei', 'Noto Sans JP', monospace"},
  {"name":"游明朝", "label":"游明朝（系统）", "family":"'Yu Mincho', '游明朝', 'YuMincho', 'Hiragino Mincho ProN', 'MS Mincho', 'Noto Sans JP', 'Doulos SIL', 'FandolSong', serif"},
  {"name":"游ゴシック", "label":"游ゴシック（系统）", "family":"'Yu Gothic', '游ゴシック', 'YuGothic', 'Hiragino Sans', 'Noto Sans JP', 'Doulos SIL', 'FandolHei', sans-serif"}
];
