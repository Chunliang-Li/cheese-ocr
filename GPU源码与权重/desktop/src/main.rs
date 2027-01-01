#![cfg_attr(not(test), windows_subsystem = "windows")]
mod exports;
mod native;
mod review;
mod view;
use base64::{engine::general_purpose::STANDARD, Engine as _};
use chrono::Local;
use serde_json::{json, Value as V};
use std::{
    collections::{HashMap, HashSet},
    fs,
    io::{BufRead, BufReader, Write},
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::{Child, ChildStdin, Command, Stdio},
    sync::{
        atomic::{AtomicBool, AtomicU64, Ordering},
        Mutex,
    },
    thread,
};
use tauri::{AppHandle, Emitter, Manager};

const NO_WINDOW: u32 = 0x08000000;
const SUFFIXES: &[&str] = &[
    "pdf", "jpg", "jpeg", "jfif", "bmp", "png", "tif", "tiff", "webp", "gif", "epub", "xps",
    "oxps", "fb2", "cbz", "mobi",
];
type Res<T> = Result<T, String>;
fn err(e: impl ToString) -> String {
    e.to_string()
}
fn text<'a>(v: &'a V, k: &str) -> &'a str {
    v[k].as_str().unwrap_or_default()
}
fn read_json(path: &Path) -> Res<V> {
    serde_json::from_slice(&fs::read(path).map_err(err)?).map_err(err)
}
fn stamp() -> String {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    format!(
        "{}-{}-{}",
        Local::now().format("%Y%m%d-%H%M%S-%3f"),
        std::process::id(),
        NEXT.fetch_add(1, Ordering::Relaxed)
    )
}
fn unique_file(path: &Path, bytes: &[u8]) -> Res<()> {
    let mut f = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(path)
        .map_err(err)?;
    f.write_all(bytes).map_err(err)
}
fn file_list(paths: Vec<PathBuf>, recursive: bool) -> Vec<PathBuf> {
    let mut results = Vec::new();
    let mut seen = HashSet::new();
    use std::os::windows::fs::MetadataExt;
    let mut todo = paths.into_iter().rev().collect::<Vec<_>>();
    while let Some(p) = todo.pop() {
        if results.len() >= 5000 {
            break;
        }
        if !p.is_absolute()
            || p.symlink_metadata()
                .map(|m| m.file_attributes() & 0x400 != 0)
                .unwrap_or(true)
            || !seen.insert(p.clone())
        {
            continue;
        }
        if p.is_file() {
            let suffix = p
                .extension()
                .and_then(|s| s.to_str())
                .unwrap_or_default()
                .to_ascii_lowercase();
            if SUFFIXES.contains(&suffix.as_str()) {
                results.push(p)
            }
        } else if p.is_dir() {
            if let Ok(entries) = p.read_dir() {
                let mut children: Vec<_> = entries
                    .flatten()
                    .filter(|e| {
                        e.file_type()
                            .is_ok_and(|t| t.is_file() || recursive && t.is_dir())
                    })
                    .map(|e| e.path())
                    .collect();
                children.sort();
                todo.extend(children.into_iter().rev());
            }
        }
    }
    results
}

struct Worker {
    child: Child,
    input: ChildStdin,
    generation: u64,
}
impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
struct Desk {
    base: PathBuf,
    out: PathBuf,
    cache: PathBuf,
    overlay: PathBuf,
    gpu: bool,
    engine: Mutex<Option<Worker>>,
    pending: Mutex<HashMap<String, V>>,
    epoch: AtomicU64,
    files: Mutex<HashSet<PathBuf>>,
    history: Mutex<Vec<V>>,
    tray: Mutex<bool>,
    review_ready: AtomicBool,
}
impl Desk {
    fn new(base: PathBuf, out: PathBuf, cache: PathBuf) -> Res<Self> {
        fs::create_dir_all(&out).map_err(err)?;
        fs::create_dir_all(&cache).map_err(err)?;
        let overlay = base.parent().ok_or("找不到程序目录")?.join("overlay");
        let gpu = overlay.join("device69.py").is_file() && overlay.join("cuda69.py").is_file();
        let mut history: Vec<V> = read_json(&cache.join("history.json"))
            .ok()
            .and_then(|v| v.as_array().cloned())
            .unwrap_or_default();
        history.retain(|v| {
            let p = Path::new(text(v, "out"));
            p.parent() == Some(&out) && p.join("index.json").is_file()
        });
        let files = history
            .iter()
            .map(|r| PathBuf::from(text(r, "path")))
            .collect();
        Ok(Self {
            base,
            out,
            cache,
            overlay,
            gpu,
            engine: Mutex::new(None),
            pending: Mutex::new(HashMap::new()),
            epoch: AtomicU64::new(0),
            files: Mutex::new(files),
            history: Mutex::new(history),
            tray: Mutex::new(false),
            review_ready: AtomicBool::new(false),
        })
    }
    fn register(&self, paths: Vec<PathBuf>) -> Res<V> {
        let mut files = self.files.lock().map_err(err)?;
        files.extend(paths.iter().cloned());
        Ok(json!(paths))
    }
    fn remember(&self, v: Option<V>) -> Res<()> {
        let mut rows = self.history.lock().map_err(err)?;
        if let Some(record) = v {
            rows.insert(0, record);
            rows.truncate(80)
        } else {
            rows.clear()
        }
        fs::write(
            self.cache.join("history.json"),
            serde_json::to_vec(&*rows).map_err(err)?,
        )
        .map_err(err)
    }
    fn file(&self, value: &V) -> Res<PathBuf> {
        let p = PathBuf::from(text(value, "path"));
        if !self.files.lock().map_err(err)?.contains(&p) || !p.is_file() {
            return Err("找不到已选文件，请重新导入".into());
        }
        Ok(p)
    }
    fn folder(&self, v: &V) -> Res<PathBuf> {
        let p = PathBuf::from(text(v, "out"));
        if p.parent() != Some(&self.out) || !p.is_dir() || p.is_symlink() {
            return Err("结果目录不存在".into());
        }
        Ok(p)
    }
    fn start(&self, app: AppHandle) -> Res<Worker> {
        let exe = self.base.join("ppsv3-env/python.exe");
        let script = self.overlay.join(if self.gpu {
            "worker69.py"
        } else {
            "worker67.py"
        });
        if !exe.is_file() || !script.is_file() {
            return Err("未找到内置运行库。请先完整解压整个目录，再双击运行。".into());
        }
        let mut child = Command::new(exe)
            .current_dir(&self.base)
            .args(["-I", "-B", "-u", "-X", "utf8"])
            .arg(script)
            .env("PADDLE_PDX_CACHE_HOME", self.cache.join("pdx"))
            .env("USERPROFILE", &self.cache)
            .env("PYTHONNOUSERSITE", "1")
            .env("HF_HUB_OFFLINE", "1")
            .env("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .creation_flags(NO_WINDOW)
            .spawn()
            .map_err(err)?;
        let input = child.stdin.take().ok_or("无法打开指令通道")?;
        let stdout = child.stdout.take().ok_or("无法读取工作进程")?;
        let generation = self.epoch.fetch_add(1, Ordering::Relaxed);
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                let Some(s) = line.strip_prefix("@ling ") else {
                    continue;
                };
                let Ok(mut event) = serde_json::from_str::<V>(s) else {
                    continue;
                };
                let desk = app.state::<Desk>();
                if matches!(text(&event, "event"), "error" | "cancelled" | "done") {
                    let record = desk
                        .pending
                        .lock()
                        .ok()
                        .and_then(|mut q| q.remove(text(&event, "id")));
                    if let Some(mut item) = record {
                        if text(&item, "op") == "ocr" && text(&event, "event") == "done" {
                            for key in [
                                "pages",
                                "seconds",
                                "lines",
                                "device",
                                "device_note",
                                "backend",
                            ] {
                                item[key] = event[key].clone();
                            }
                            if let Err(e) = desk.remember(Some(item)) {
                                event["history_error"] = json!(e)
                            }
                        }
                    }
                }
                let _ = app.emit("work", event);
            }
            let desk = app.state::<Desk>();
            if let Ok(mut engine) = desk.engine.lock() {
                if engine.as_ref().is_some_and(|p| p.generation == generation) {
                    *engine = None;
                    if let Ok(mut pending) = desk.pending.lock() {
                        for (id, _) in pending.drain() {
                            let _=app.emit("work",json!({"id":id,"event":"error","error":"本地引擎意外退出。可重试，或降低分辨率后再试。"}));
                        }
                    }
                }
            };
        });
        Ok(Worker {
            child,
            input,
            generation,
        })
    }
    fn send(&self, app: AppHandle, mut req: V) -> Res<V> {
        let id = text(&req, "id").to_owned();
        if id.len() > 64
            || id.is_empty()
            || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
        {
            return Err("无效任务编号".into());
        }
        let mut engine = self.engine.lock().map_err(err)?;
        if req.get("control").is_some() {
            if engine.is_none() {
                return Err("任务尚未运行".into());
            }
        } else {
            let op = text(&req, "op").to_owned();
            let mut record =
                json!({"id":id,"op":op,"when":Local::now().format("%m-%d %H:%M").to_string()});
            if op != "generate" {
                record["path"] = json!(self.file(&req)?)
            }
            match op.as_str() {
                "ocr" => {
                    if text(&req, "mode") != "text" {
                        return Err("此版本仅支持本地快速文字".into());
                    }
                    if !matches!(text(&req, "device"), "cpu" | "auto" | "gpu:0") {
                        return Err("无效的识别设备".into());
                    }
                    if !self.gpu && text(&req, "device") == "gpu:0" {
                        return Err("当前程序是 CPU 版，请使用自动选择或仅 CPU".into());
                    }
                    let stem = Path::new(text(&req, "path"))
                        .file_stem()
                        .and_then(|v| v.to_str())
                        .unwrap_or("OCR")
                        .chars()
                        .take(40)
                        .collect::<String>();
                    let out = self.out.join(format!("{}-{}", stem, stamp()));
                    req["out"] = json!(out);
                    req["preview"] = json!(true);
                    if req["strategy"] == "scan" {
                        let restore = req["restore_layout"].as_bool().unwrap_or(true);
                        req["restore_layout"] = json!(restore);
                        record["restore_layout"] = json!(restore);
                    } else if let Some(fields) = req.as_object_mut() {
                        fields.remove("restore_layout");
                    }
                    for k in ["out", "mode", "strategy", "dpi"] {
                        record[k] = req[k].clone()
                    }
                }
                "generate" => {
                    if text(&req, "text").len() > 8192 {
                        return Err("编码内容过长，请缩短后重试".into());
                    }
                    req["dest"] = json!(self.out.join(format!("码图-{}.png", stamp())));
                }
                "searchable" => {
                    let out = self.folder(&req)?;
                    req["dest"] = json!(out.join(format!("导出-{}.pdf", stamp())));
                }
                "decode" | "preview" => (),
                _ => return Err("未知操作".into()),
            }
            if engine.is_none() {
                *engine = Some(self.start(app)?)
            }
            let mut pending = self.pending.lock().map_err(err)?;
            if pending.contains_key(&id) {
                return Err("重复任务".into());
            }
            pending.insert(id.clone(), record);
        }
        let pipe = &mut engine.as_mut().ok_or("引擎未启动")?.input;
        let data = serde_json::to_string(&req).map_err(err)?;
        if writeln!(pipe, "{}", data)
            .and_then(|_| pipe.flush())
            .is_err()
        {
            self.pending.lock().map_err(err)?.remove(&id);
            return Err("无法发送任务，稍后请重试".into());
        }
        Ok(json!({"id":id,"out":req["out"]}))
    }
    fn page(&self, req: &V) -> Res<V> {
        let out = self.folder(req)?;
        let n = req["page"].as_u64().ok_or("无效页码")?;
        let stem = format!("page-{n:05}");
        let data = read_json(&out.join(format!("{stem}.json")))?;
        let ocr = &data["overall_ocr_res"];
        let preview = fs::read(out.join(format!("{stem}.jpg")))
            .ok()
            .map(|b| STANDARD.encode(b));
        let form = read_json(&out.join(format!("{stem}.forms.json"))).unwrap_or_else(|_| json!([]));
        let md = fs::read_to_string(out.join(format!("{stem}.md"))).unwrap_or_default();
        let mut result = json!({"text":ocr["rec_texts"], "boxes":ocr["rec_boxes"], "preview":preview,
            "forms":form, "md":md, "meta":data["lingocr"], "figures":figure_boxes(&data)});
        // Expose only text changes from the current scan, never the full recognition payload.
        if let Some(changes) = data["symbol_review_v1"]["changes"].as_array() {
            result["symbols67"] = V::Array(changes.iter().filter_map(|c| {
                let i = c["i"].as_u64()?;
                let method = c["method"].as_str()?;
                if !matches!(method, "asp67" | "star67" | "tail67" | "pinyin67") ||
                    i >= ocr["rec_texts"].as_array()?.len() as u64 { return None; }
                Some(json!({"i": i, "method": method, "old": c["old"].as_str()?, "new": c["new"].as_str()?}))
            }).collect());
        }
        if !data["layout_v1"].is_null() {
            if let Some(layout) = preview_layout::project(&data) {
                result["layout_v1"] = layout;
            } else {
                result["layout_warning"] = json!("页面结构无效，文字按原框显示");
            }
        }
        Ok(result)
    }
}

// A missing file means v1.0.0. Unreadable or invalid metadata must not silently
// downgrade a component or make a newer local installation look outdated.
fn component_table(base: &Path) -> Res<V> {
    use std::{io::Read, os::windows::fs::MetadataExt};
    let path = base.join("component-versions.json");
    let meta = match path.symlink_metadata() {
        Ok(value) => value,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(V::Null),
        Err(e) => return Err(err(e)),
    };
    if !meta.is_file() || meta.file_attributes() & 0x400 != 0 || meta.len() > 4096 {
        return Err("本机组件版本表无效".into());
    }
    let mut bytes = Vec::new();
    fs::File::open(path)
        .map_err(err)?
        .take(4097)
        .read_to_end(&mut bytes)
        .map_err(err)?;
    if bytes.len() as u64 != meta.len() {
        return Err("组件版本表发生变化，请重试".into());
    }
    let table: V = serde_json::from_slice(&bytes).map_err(err)?;
    if !table.is_object()
        || !["engine", "model"]
            .iter()
            .all(|key| table[*key].is_string())
    {
        return Err("本机组件版本表格式错误".into());
    }
    Ok(table)
}

// No model HTML, paths or replacement text may enter the SVG projection.
// Decode blocks separately: a corrupt block must not invalidate its neighbours.
mod preview_layout {
    use super::{json, V};
    use serde::{Deserialize, Serialize};

    #[derive(Deserialize, Serialize)]
    struct Run {
        i: usize,
        #[serde(skip_serializing_if = "Option::is_none")]
        a: Option<usize>,
        #[serde(skip_serializing_if = "Option::is_none")]
        b: Option<usize>,
        #[serde(default)]
        line: usize,
    }

    #[derive(Deserialize, Serialize)]
    struct Line {
        x: f64,
        right: f64,
        baseline: f64,
        runs: Vec<Run>,
    }

    #[derive(Deserialize, Serialize)]
    struct Cell {
        r: usize,
        c: usize,
        rs: usize,
        cs: usize,
        runs: Vec<Run>,
        align: String,
        #[serde(default)]
        vertical: bool,
        #[serde(default)]
        diagonal: bool,
        #[serde(default)]
        review: bool,
    }

    #[derive(Deserialize, Serialize)]
    struct Block {
        #[serde(rename = "box")]
        rect: [f64; 4],
        #[serde(flatten)]
        content: Content,
    }

    #[derive(Deserialize, Serialize)]
    #[serde(tag = "kind", rename_all = "snake_case")]
    enum Content {
        Line {
            runs: Vec<Run>,
        },
        Paragraph {
            role: String,
            em: f64,
            pitch: f64,
            lines: Vec<Line>,
        },
        Table {
            id: String,
            source: String,
            em: f64,
            xs: Vec<f64>,
            ys: Vec<f64>,
            header_rows: usize,
            #[serde(default)]
            borderless_sides: Vec<String>,
            #[serde(default)]
            borderless: bool,
            cells: Vec<Cell>,
        },
    }

    impl Block {
        fn valid(&self, w: f64, h: f64, lengths: &[usize]) -> bool {
            let [l, t, r, b] = self.rect;
            if !(0. <= l && l < r && r <= w && 0. <= t && t < b && b <= h) {
                return false;
            }
            let reference = |run: &Run| {
                lengths.get(run.i).is_some_and(|&n| match (run.a, run.b) {
                    (None, None) => true,
                    (Some(a), Some(b)) => a < b && b <= n,
                    _ => false,
                })
            };
            let axis = |v: &[f64], lo: f64, hi: f64| {
                v.len() >= 2
                    && v[0] == lo
                    && v.last() == Some(&hi)
                    && v.windows(2).all(|p| p[0] < p[1])
            };
            match &self.content {
                Content::Line { runs } => runs.len() == 1 && reference(&runs[0]),
                Content::Paragraph {
                    role,
                    em,
                    pitch,
                    lines,
                } => {
                    matches!(
                        role.as_str(),
                        "body" | "note" | "gloss" | "example" | "heading"
                    ) && *em > 0.
                        && *pitch > 0.
                        && !lines.is_empty()
                        && lines.iter().all(|line| {
                            0. <= line.x
                                && line.x < line.right
                                && line.right <= w
                                && (0.0..=h).contains(&line.baseline)
                                && !line.runs.is_empty()
                                && line.runs.iter().all(reference)
                        })
                }
                Content::Table {
                    id,
                    source,
                    em,
                    xs,
                    ys,
                    header_rows,
                    borderless_sides,
                    borderless: _,
                    cells,
                } => {
                    matches!(source.as_str(), "geometry" | "model")
                        && !id.is_empty()
                        && id.len() <= 64
                        && id
                            .bytes()
                            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
                        && *em > 0.
                        && axis(xs, l, r)
                        && axis(ys, t, b)
                        && *header_rows < ys.len()
                        && !cells.is_empty()
                        && borderless_sides
                            .iter()
                            .all(|s| matches!(s.as_str(), "left" | "right"))
                        && cells.iter().all(|c| {
                            c.rs > 0
                                && c.cs > 0
                                && c.r.saturating_add(c.rs) < ys.len()
                                && c.c.saturating_add(c.cs) < xs.len()
                                && matches!(c.align.as_str(), "left" | "center" | "right")
                                && c.runs.iter().all(reference)
                        })
                }
            }
        }
    }

    pub(super) fn project(data: &V) -> Option<V> {
        let raw = &data["layout_v1"];
        let (w, h) = (raw["width"].as_u64()?, raw["height"].as_u64()?);
        let blocks = raw["blocks"].as_array()?;
        if raw["version"] != 1 || w == 0 || h == 0 || blocks.len() > 32768 {
            return None;
        }
        let lengths: Vec<_> = data["overall_ocr_res"]["rec_texts"]
            .as_array()?
            .iter()
            .map(|s| s.as_str().unwrap_or_default().chars().count())
            .collect();
        let valid: Vec<_> = blocks
            .iter()
            .filter_map(|b| Block::deserialize(b).ok())
            .filter(|b| b.valid(w as f64, h as f64, &lengths))
            .collect();
        let mut warnings: Vec<_> = raw["warnings"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(V::as_str)
            .collect();
        if valid.len() != blocks.len() {
            warnings.push("部分结构无效，未接管的文字按原框显示");
        }
        Some(
            json!({"version":1, "width":w, "height":h, "blocks":valid, "warnings":warnings,
            "rereads":raw["rereads"].as_u64().unwrap_or_default(),
            "elapsed_ms":raw["elapsed_ms"].as_f64().unwrap_or_default()}),
        )
    }
}

// Project only geometry, never markup or a path from the engine into the WebView.
// Titles and table cells remain editable text. Fall back to the detector for older pages.
fn figure_boxes(data: &V) -> Vec<V> {
    for (items, label, coords) in [
        (&data["parsing_res_list"], "block_label", "block_bbox"),
        (&data["layout_det_res"]["boxes"], "label", "coordinate"),
    ] {
        let mut boxes = Vec::new();
        for block in items.as_array().into_iter().flatten() {
            if !matches!(
                text(block, label),
                "image"
                    | "figure"
                    | "chart"
                    | "flowchart"
                    | "seal"
                    | "header_image"
                    | "footer_image"
            ) {
                continue;
            }
            let Some(rect) = block[coords].as_array() else {
                continue;
            };
            if rect.len() == 4
                && rect.iter().all(V::is_number)
                && rect[2].as_f64() > rect[0].as_f64()
                && rect[3].as_f64() > rect[1].as_f64()
            {
                boxes.push(json!({"box": rect}));
            }
        }
        if !boxes.is_empty() {
            return boxes;
        }
    }
    Vec::new()
}

// dispatch already runs on the blocking pool. Never borrow the busy OCR worker for a probe.
fn probe_devices(base: &Path, overlay: &Path) -> Res<V> {
    use std::io::Read;
    use std::time::{Duration, Instant};

    let mut child = Command::new(base.join("ppsv3-env/python.exe"))
        .current_dir(base)
        .args(["-I", "-B", "-X", "utf8"])
        .arg(overlay.join("device69.py"))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .creation_flags(NO_WINDOW)
        .spawn()
        .map_err(|e| format!("无法启动显卡检测：{e}"))?;
    let deadline = Instant::now() + Duration::from_secs(20);
    // Drain the pipe concurrently so even an unexpectedly verbose runtime cannot block on it.
    let stdout = child.stdout.take().expect("piped stdout");
    let reader = thread::spawn(move || {
        let mut data = String::new();
        stdout.take(65536).read_to_string(&mut data).map(|_| data)
    });
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) if reader.is_finished() => break status,
            Ok(_) if Instant::now() < deadline => thread::sleep(Duration::from_millis(40)),
            result => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(match result {
                    Err(e) => format!("无法读取显卡检测状态：{e}"),
                    _ => "显卡检测超时，请先使用 CPU".into(),
                });
            }
        }
    };
    if !status.success() {
        return Err("显卡检测未能完成，请检查运行库与驱动程序".into());
    }
    let output = reader
        .join()
        .ok()
        .and_then(Result::ok)
        .ok_or("无法读取显卡检测结果")?;
    let data: V = serde_json::from_str(&output).map_err(|_| "显卡检测返回的格式不正确")?;
    if !data["available"].is_boolean()
        || !["name", "reason", "detail"]
            .iter()
            .all(|&key| data[key].is_string())
    {
        return Err("显卡检测结果不完整".into());
    }
    Ok(data)
}

// Never pass a URL, a filesystem path or a command from the manifest to the OS.
const SETUP: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/cheese-ocr-Windows-Setup.exe"));
fn stable_version(text: &str) -> Option<[u32; 3]> {
    let mut parts = text.split('.');
    let mut version = [0; 3];
    for n in &mut version {
        let s = parts.next()?;
        if s.len() > 6 || (s.len() > 1 && s.starts_with('0')) || !s.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        *n = s.parse().ok()?;
    }
    parts.next().is_none().then_some(version)
}

fn open_setup(ctx: &Desk, version: &str, api: bool) -> Res<V> {
    use std::{io::Read, os::windows::fs::{MetadataExt, OpenOptionsExt}};
    let installed = stable_version(env!("CARGO_PKG_VERSION")).ok_or("本机版本号无效")?;
    if !stable_version(version).is_some_and(|v| v > installed) {
        return Err("请重新检测稳定版。".into());
    }
    if !ctx.pending.lock().map_err(err)?.is_empty() {
        return Err("请等当前识别完成后再更新。".into());
    }
    let root = ctx.base.parent().ok_or("缺少程序目录")?;
    let path = root.join("cheese-ocr-Windows-Setup.exe");
    let wrong = "安装助手缺失或版本不一致，请从发布页获取完整包。";
    let meta = path.symlink_metadata().map_err(|_| wrong)?;
    if !meta.is_file() || meta.file_attributes() & 0x400 != 0 || meta.len() != SETUP.len() as u64 {
        return Err(wrong.into());
    }
    // Hold a read-only sharing lock until CreateProcess has opened the checked file.
    let mut file = fs::OpenOptions::new().read(true).share_mode(1).open(&path).map_err(|_| wrong)?;
    let mut bytes = vec![];
    (&mut file).take(SETUP.len() as u64 + 1).read_to_end(&mut bytes).map_err(err)?;
    if bytes != SETUP { return Err(wrong.into()); }
    Command::new(&path).current_dir(root)
        .args([if ctx.gpu { "GPU" } else { "CPU" }, version, if api { "api" } else { "raw" }])
        .spawn().map_err(|_| "无法打开安装助手。请检查 .NET Framework 4.8 或到发布页下载。")?;
    Ok(V::Null)
}

#[cfg(test)]
#[test]
fn setup_accepts_only_stable_versions() {
    assert_eq!(stable_version("1.10.0"), Some([1, 10, 0]));
    for input in ["1.3", "1.3.0-beta", "1.3.0.0", "1.03.1", "1.2.3 ", "1.2.+3", "1..9", "../a"] {
        assert_eq!(stable_version(input), None);
    }
    assert!(SETUP.starts_with(b"MZ"));
}

fn bring(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}
fn trigger(app: &AppHandle, kind: &str) {
    bring(app);
    let _ = app.emit("shortcut", kind);
}
fn command(app: AppHandle, mut req: V) -> Res<V> {
    let ctx = app.state::<Desk>();
    let kind = text(&req, "op").to_string();
    match kind.as_str() {
        "init" => {
            let argv = file_list(
                std::env::args_os().skip(1).map(PathBuf::from).collect(),
                false,
            );
            let boot = std::env::args()
                .skip(1)
                .find(|a| matches!(a.as_str(), "--capture" | "--paste" | "--codes"));
            Ok(
                json!({"view":view::render(),"files":ctx.register(argv)?,"boot":boot,"out":ctx.out,"gpu":ctx.gpu,
                "history":ctx.history.lock().map_err(err)?.clone(),"version":env!("CARGO_PKG_VERSION")}),
            )
        }
        "components" => component_table(&ctx.base),
        "install_stable" => open_setup(&ctx, text(&req, "version"), req["api"] == true),
        "devices" => {
            let result = if ctx.gpu {
                probe_devices(&ctx.base, &ctx.overlay)
            } else {
                Err("未安装 GPU 运行库，请使用 CPU".into())
            };
            Ok(result.unwrap_or_else(
                |reason| json!({"available":false, "name":"", "reason":reason, "detail":""}),
            ))
        }
        "files" | "folder" => {
            let dialog = rfd::FileDialog::new();
            let selected = if kind == "folder" {
                dialog.pick_folder().into_iter().collect()
            } else {
                dialog
                    .add_filter("文档与图像", SUFFIXES)
                    .pick_files()
                    .unwrap_or_default()
            };
            let populated = !selected.is_empty();
            let paths = file_list(selected, req["recursive"] == true);
            if populated && paths.is_empty() {
                return Err("没有支持的图片或文档".into());
            }
            ctx.register(paths)
        }
        "capture" | "paste" => {
            let dest = ctx.out.join(format!(
                "{}-{}.bmp",
                if kind == "capture" {
                    "截图"
                } else {
                    "剪贴板"
                },
                stamp()
            ));
            if kind == "capture" {
                let w = app.get_webview_window("main").ok_or("主窗口不可用")?;
                w.hide().map_err(err)?;
                let result = native::capture(&dest);
                bring(&app);
                result?;
            } else {
                native::paste(&dest)?
            }
            ctx.register(vec![dest])
        }
        "copy" => {
            native::copy_text(text(&req, "text"))?;
            Ok(V::Null)
        }
        "page" => ctx.page(&req),
        "review_ready" => {
            ctx.review_ready.store(true, Ordering::Release);
            Ok(V::Null)
        }
        "review_load" => review::load(&ctx.folder(&req)?),
        "review_save" => review::save(&ctx.folder(&req)?, req["value"].take()),
        "index" => read_json(&ctx.folder(&req)?.join("index.json")),
        "export" => exports::save_as(&ctx.base, &ctx.folder(&req)?, &req),
        "document" => {
            let name = if text(&req, "format") == "md" {
                "document.md"
            } else {
                "document.txt"
            };
            Ok(json!(
                fs::read_to_string(ctx.folder(&req)?.join(name)).map_err(err)?
            ))
        }
        "save" => {
            let ext = if text(&req, "format") == "md" {
                "md"
            } else {
                "txt"
            };
            let dest = ctx.folder(&req)?.join(format!("校订-{}.{}", stamp(), ext));
            unique_file(&dest, text(&req, "text").as_bytes())?;
            Ok(json!(dest))
        }
        "project" | "update_releases" => {
            use std::ptr::{null, null_mut};
            use windows_sys::{core::w, Win32::UI::Shell::ShellExecuteW};

            // The WebView and the remote manifest cannot choose the destination.
            let target = if kind == "project" {
                w!("https://github.com/Chunliang-Li/cheese-ocr")
            } else {
                w!("https://github.com/Chunliang-Li/cheese-ocr-updates/releases")
            };
            let status =
                unsafe { ShellExecuteW(null_mut(), w!("open"), target, null(), null(), 1) };
            if status as isize <= 32 {
                return Err("无法打开默认浏览器，请检查浏览器设置".into());
            }
            Ok(V::Null)
        }
        "open" => {
            let out = if text(&req, "out").is_empty() {
                ctx.out.clone()
            } else {
                ctx.folder(&req)?
            };
            let win = std::env::var_os("SystemRoot").ok_or("找不到系统目录")?;
            Command::new(PathBuf::from(win).join("explorer.exe"))
                .arg(out)
                .spawn()
                .map_err(err)?;
            Ok(V::Null)
        }
        "clear" => {
            ctx.remember(None)?;
            Ok(V::Null)
        }
        "history" => Ok(json!(ctx.history.lock().map_err(err)?.clone())),
        "hotkeys" => {
            if req["enabled"] == true {
                let app = app.clone();
                native::start_hotkeys(move |k| {
                    let copy = app.clone();
                    let kind = k.to_owned();
                    let _ = app.run_on_main_thread(move || trigger(&copy, &kind));
                })?
            } else {
                native::stop_hotkeys()?
            }
            Ok(V::Null)
        }
        "tray" => {
            *ctx.tray.lock().map_err(err)? = req["enabled"] == true;
            Ok(V::Null)
        }
        "quit" => {
            app.exit(0);
            Ok(V::Null)
        }
        "release" => {
            let mut engine = ctx.engine.lock().map_err(err)?;
            if !ctx.pending.lock().map_err(err)?.is_empty() {
                return Err("任务运行中，稍后再释放".into());
            }
            *engine = None;
            Ok(V::Null)
        }
        "control" => {
            if !matches!(text(&req, "control"), "stop" | "pause" | "resume") {
                return Err("未知操作".into());
            }
            ctx.send(app.clone(), req)
        }
        "ocr" | "generate" | "decode" | "searchable" | "preview" => {
            req.as_object_mut().ok_or("无效的请求")?.remove("control");
            ctx.send(app.clone(), req)
        }
        _ => Err("无法执行此命令".into()),
    }
}

#[tauri::command]
async fn dispatch(app: AppHandle, req: V) -> Res<V> {
    tauri::async_runtime::spawn_blocking(move || command(app, req))
        .await
        .map_err(err)?
}

fn cpu_runtime(root: &Path) -> Res<PathBuf> {
    let base = root.join("app");
    if !base.join("ppsv3-env/python.exe").is_file()
        || !base.join("ppsv3-tables/crop60.py").is_file()
        || !root.join("overlay/worker67.py").is_file()
    {
        return Err("找不到配套的 cheeseocrV1.1 运行库，请完整解压正式版后再启动。".into());
    }
    Ok(base)
}

fn ui_context() -> tauri::Context<tauri::Wry> {
    tauri::generate_context!()
}

fn start() -> Res<()> {
    use tauri::menu::{Menu, MenuItem};
    use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
    let exe = std::env::current_exe().map_err(err)?;
    let root = exe.parent().ok_or("找不到程序目录")?.to_path_buf();
    let base = cpu_runtime(&root)?;
    let out = root.join("识别结果");
    let cache = root.join("用户设置");
    let desk = Desk::new(base, out, cache)?;
    let app = tauri::Builder::default()
        .manage(desk)
        .setup(|app| {
            let show = MenuItem::with_id(app, "show", "打开工作台", true, None::<&str>)?;
            let shot = MenuItem::with_id(app, "capture", "框选截图", true, None::<&str>)?;
            let paste = MenuItem::with_id(app, "paste", "识别剪贴板", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出 cheese-ocr", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &shot, &paste, &quit])?;
            let mut tray = TrayIconBuilder::new()
                .tooltip("cheese-ocr · cheeseocrV1.1")
                .menu(&menu)
                .show_menu_on_left_click(false);
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone())
            }
            tray.on_menu_event(|app, event| match event.id().as_ref() {
                "show" => bring(app),
                "capture" => trigger(app, "capture"),
                "paste" => trigger(app, "paste"),
                "quit" => trigger(app, "quit"),
                _ => (),
            })
            .on_tray_icon_event(|tray, event| {
                if matches!(
                    event,
                    TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    }
                ) {
                    bring(tray.app_handle())
                }
            })
            .build(app)?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![dispatch])
        .on_window_event(|w, event| {
            use tauri::{DragDropEvent, WindowEvent};
            let ctx = w.state::<Desk>();
            match event {
                WindowEvent::DragDrop(DragDropEvent::Drop { paths, .. }) => {
                    let files = file_list(paths.clone(), true);
                    if let Ok(allowed) = ctx.register(files) {
                        let _ = w.emit("incoming", allowed);
                    }
                }
                WindowEvent::DragDrop(DragDropEvent::Enter { .. }) => {
                    let _ = w.emit("over", true);
                }
                WindowEvent::DragDrop(DragDropEvent::Leave) => {
                    let _ = w.emit("over", false);
                }
                WindowEvent::CloseRequested { api, .. } => {
                    if ctx.tray.lock().map(|v| *v).unwrap_or_default() {
                        api.prevent_close();
                        let _ = w.hide();
                    } else if ctx.review_ready.load(Ordering::Acquire)
                        && w.emit("shortcut", "quit").is_ok()
                    {
                        // Before the JS listener is registered, a failed startup must still close.
                        api.prevent_close();
                    }
                }
                _ => (),
            }
        })
        .build(ui_context())
        .map_err(err)?;
    app.run(|app, event| {
        if matches!(event, tauri::RunEvent::Exit) {
            let _ = native::stop_hotkeys();
            if let Ok(mut p) = app.state::<Desk>().engine.lock() {
                *p = None;
            }
        }
    });
    Ok(())
}

fn main() {
    if let Err(message) = start() {
        rfd::MessageDialog::new()
            .set_title("cheese-ocr 无法启动")
            .set_description(&format!(
                "{}\n请检查目录可写，并确认系统已安装 Microsoft Edge WebView2 运行时。",
                message
            ))
            .set_level(rfd::MessageLevel::Error)
            .show();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    #[ignore = "requires the companion app and local device probe"]
    fn gpu_probe_uses_the_companion_environment() {
        let root = PathBuf::from(std::env::var_os("CHEESE_TEST_GPU").unwrap());
        let base = cpu_runtime(&root).unwrap();
        let overlay = root.join("overlay");
        let data = probe_devices(&base, &overlay).unwrap();
        assert!(overlay.join("worker69.py").is_file());
        assert!(data["available"] == true || !text(&data, "reason").is_empty());
        if data["available"] == true {
            assert!(text(&data, "detail").contains("cheeseocrV1.1"));
            assert!(!text(&data, "name").is_empty());
        }
    }

    #[test]
    fn editor_assets_are_offline() {
        let context = ui_context();
        let ui = Path::new(env!("CARGO_MANIFEST_DIR")).join("ui");
        let mut fonts = 0;
        for entry in fs::read_dir(ui.join("fonts")).unwrap() {
            let path = entry.unwrap().path();
            let key = path.strip_prefix(&ui).unwrap().to_path_buf().into();
            let data = context.assets().get(&key).expect("missing local asset");
            let bytes = fs::read(&path).unwrap();
            assert!(data.as_ref() == bytes.as_slice(), "changed asset: {path:?}");
            if matches!(
                path.extension().and_then(|v| v.to_str()),
                Some("ttf" | "otf")
            ) {
                fonts += 1;
            }
        }
        assert_eq!(fonts, 6);
        for name in [
            "editor66",
            "fonts66",
            "ipa66",
            "typeset66",
            "page66",
            "desk",
        ] {
            let key = PathBuf::from(format!("{name}.js")).into();
            assert!(context.assets().get(&key).is_some(), "{name}");
        }
        let html = view::render();
        for name in [
            "layout-mode",
            "line-mode",
            "font66",
            "box66",
            "grid66",
            "ipa66",
            "reflow66",
        ] {
            assert_eq!(html.matches(&format!("id=\"{name}\"")).count(), 1);
        }
    }

    #[test]
    fn interactive_manual_is_bundled() {
        let context = ui_context();
        let ui = Path::new(env!("CARGO_MANIFEST_DIR")).join("ui");
        for entry in fs::read_dir(ui.join("manual")).unwrap() {
            let file = entry.unwrap().path();
            let key = file.strip_prefix(&ui).unwrap().to_path_buf().into();
            let data = context.assets().get(&key).expect("missing manual asset");
            assert_eq!(data.as_ref(), fs::read(&file).unwrap().as_slice());
        }
        for name in ["help.html", "guide68.js"] {
            assert!(context.assets().get(&PathBuf::from(name).into()).is_some());
        }
        let view = view::render();
        assert!(!view.contains("{{manual}}"));
        for id in ["guide-open68", "guide68", "handbook", "query", "reading"] {
            assert_eq!(view.matches(&format!("id=\"{id}\"")).count(), 1);
        }
    }

    #[test]
    fn legacy_package_is_distinct_from_broken_metadata() {
        let base = std::env::temp_dir().join(stamp());
        fs::create_dir(&base).unwrap();
        let file = base.join("component-versions.json");
        assert_eq!(component_table(&base).unwrap(), V::Null);
        let versions = json!({"engine":"2.2.0","model":"1.0.3","layout":"1.1.0"});
        fs::write(&file, versions.to_string()).unwrap();
        assert_eq!(component_table(&base).unwrap(), versions);
        for bad in [
            "null".to_owned(),
            "{}".to_owned(),
            " ".repeat(4097),
            "[".to_owned(),
        ] {
            fs::write(&file, bad).unwrap();
            assert!(component_table(&base).is_err());
        }
        fs::remove_file(file).unwrap();
        fs::remove_dir(base).unwrap();
    }

    #[test]
    fn preview_layout_projects_geometry_and_unicode_references_per_block() {
        let mut data = json!({"overall_ocr_res":{"rec_texts":["𠀀口"]},
            "layout_v1":{"version":1,"width":110,"height":100,"blocks":[
                {"kind":"table","id":"t1","source":"geometry","box":[5,0,105,90],
                 "borderless":true,"xs":[5,55,105],"ys":[0,90],"em":18,"header_rows":0,"cells":[
                    {"r":0,"c":0,"rs":1,"cs":1,"align":"center","html":"not passed",
                     "runs":[{"i":0,"a":0,"b":1,"text":"not passed"}]},
                    {"r":0,"c":1,"rs":1,"cs":1,"align":"center","runs":[{"i":0,"a":1,"b":2}]}]},
                {"kind":"line","box":[0,0,4,4],"runs":[{"i":0,"a":1,"b":3}]},
                {"kind":"line","box":[0,0,4,4],"runs":[{"i":7}]}]}});
        let layout = preview_layout::project(&data).unwrap();
        assert_eq!(layout["blocks"].as_array().unwrap().len(), 1);
        assert_eq!(layout["blocks"][0]["cells"][1]["runs"][0]["b"], 2);
        assert_eq!(layout["blocks"][0]["borderless"], true);
        assert!(!layout.to_string().contains("not passed"));
        assert_eq!(layout["warnings"].as_array().unwrap().len(), 1);
        data["layout_v1"]["version"] = json!(2);
        assert!(preview_layout::project(&data).is_none());
        assert!(preview_layout::project(&json!({})).is_none());
    }

    #[test]
    fn preview_projects_only_valid_figure_geometry() {
        let detector = json!({"boxes":[{"label":"figure","coordinate":[30,45,90,120]}]});
        let page = json!({"parsing_res_list":[
            {"block_label":"chart", "block_bbox":[0.5,50,156,98], "block_content":"untrusted"},
            {"block_label":"figure_title", "block_bbox":[0,10,40,20]},
            {"block_label":"table", "block_bbox":[0,60,100,150]},
            {"block_label":"image", "block_bbox":[5,1,1,7]},
            {"block_label":"seal", "block_bbox":[0,1,"5",4]}
        ],"layout_det_res":detector});
        assert_eq!(figure_boxes(&page), vec![json!({"box":[0.5,50,156,98]})]);
        assert_eq!(
            figure_boxes(&json!({"layout_det_res":detector})),
            vec![json!({"box":[30,45,90,120]})]
        );
        assert!(figure_boxes(&json!({})).is_empty());
    }
    #[test]
    fn unique() {
        assert_ne!(stamp(), stamp());
    }
    #[test]
    fn listing() {
        let path = std::env::temp_dir().join(stamp());
        std::fs::create_dir(&path).unwrap();
        let sample = path.join("音标 · ɯ.PDF");
        unique_file(&sample, b"test").unwrap();
        assert!(unique_file(&sample, b"bad").is_err());
        assert_eq!(
            file_list(vec![sample.clone(), path.clone()], false),
            vec![sample.clone()]
        );
        assert_eq!(std::fs::read(&sample).unwrap(), b"test");
        std::fs::remove_file(sample).unwrap();
        std::fs::remove_dir(path).unwrap();
    }
}
