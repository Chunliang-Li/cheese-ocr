#![cfg_attr(not(test), windows_subsystem = "windows")]
mod exports;
mod native;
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
        atomic::{AtomicU64, Ordering},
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
    full: bool,
    gpu: bool,
    engine: Mutex<Option<Worker>>,
    pending: Mutex<HashMap<String, V>>,
    epoch: AtomicU64,
    files: Mutex<HashSet<PathBuf>>,
    history: Mutex<Vec<V>>,
    tray: Mutex<bool>,
}
impl Desk {
    fn new(base: PathBuf, out: PathBuf, cache: PathBuf) -> Res<Self> {
        fs::create_dir_all(&out).map_err(err)?;
        fs::create_dir_all(&cache).map_err(err)?;
        let full = base
            .join("ppsv3-tables/models/PP-DocLayout-L/inference.pdiparams")
            .is_file()
            && base
                .join("tables-experimental/models/SLANeXt_wired/inference.pdiparams")
                .is_file();
        let gpu = base
            .join("ppsv3-env/Lib/site-packages/nvidia/cublas/bin")
            .is_dir();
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
            full,
            gpu,
            engine: Mutex::new(None),
            pending: Mutex::new(HashMap::new()),
            epoch: AtomicU64::new(0),
            files: Mutex::new(files),
            history: Mutex::new(history),
            tray: Mutex::new(false),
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
        let script = self.base.join("ppsv3-tables/studio_worker.py");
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
                    if text(&req, "mode") == "structure" && !self.full {
                        return Err("未安装完整排版组件，请选择快速文字".into());
                    }
                    if text(&req, "device") == "gpu:0" && !self.gpu {
                        return Err("当前程序使用 CPU 运行库".into());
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
        Ok(
            json!({"text":ocr["rec_texts"], "boxes":ocr["rec_boxes"], "preview":preview,
                "forms":form, "md":md, "meta":data["lingocr"], "figures":figure_boxes(&data)}),
        )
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
        || !["engine", "model", "layout"]
            .iter()
            .all(|key| table[*key].is_string())
    {
        return Err("本机组件版本表格式错误".into());
    }
    Ok(table)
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
fn probe_devices(base: &Path) -> Res<V> {
    use std::io::Read;
    use std::time::{Duration, Instant};

    let mut child = Command::new(base.join("ppsv3-env/python.exe"))
        .current_dir(base)
        .args(["-I", "-B", "-X", "utf8", "ppsv3-tables/device_info.py"])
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
                json!({"view":view::render(),"files":ctx.register(argv)?,"boot":boot,"out":ctx.out,"full":ctx.full,"gpu":ctx.gpu,
                "history":ctx.history.lock().map_err(err)?.clone(),"version":env!("CARGO_PKG_VERSION")}),
            )
        }
        "components" => component_table(&ctx.base),
        "devices" => {
            let result = if ctx.gpu {
                probe_devices(&ctx.base)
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

fn start() -> Res<()> {
    use tauri::menu::{Menu, MenuItem};
    use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
    let exe = std::env::current_exe().map_err(err)?;
    let root = exe.parent().ok_or("找不到程序目录")?.to_path_buf();
    let base = if root.join("app/ppsv3-env/python.exe").is_file() {
        root.join("app")
    } else {
        root.clone()
    };
    let out = if base == root {
        root.join("output/工作台")
    } else {
        root.join("识别结果")
    };
    let cache = if base == root {
        root.join("output/工作台设置")
    } else {
        root.join("用户设置")
    };
    if !base.join("ppsv3-env/python.exe").exists() {
        return Err("找不到运行库，请将压缩包全部解压后再运行 cheese-ocr.exe。".into());
    }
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
                .tooltip("cheese-ocr 识读工作台")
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
                    } else if ctx
                        .pending
                        .lock()
                        .map(|p| !p.is_empty())
                        .unwrap_or_default()
                    {
                        api.prevent_close();
                        let _ = w.emit("shortcut", "quit");
                    }
                }
                _ => (),
            }
        })
        .build(tauri::generate_context!())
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
