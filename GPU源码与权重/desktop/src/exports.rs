use crate::{json, text, Res, V};
use std::{
    collections::HashSet,
    fs::{self, File},
    io::{self, BufWriter, Read, Write},
    os::windows::fs::MetadataExt,
    path::{Path, PathBuf},
};

pub(super) fn save_as(base: &Path, out: &Path, req: &V) -> Res<V> {
    let (ext, label) = match text(req, "format") {
        "md" => ("md", "Markdown 文档"),
        "txt" => ("txt", "纯文本"),
        "docx" => ("docx", "Word 文档"),
        _ => return Err("请选择 Word、Markdown 或纯文本格式".into()),
    };
    // The result folder is named <source stem>-YYYYMMDD-HHMMSS-mmm-pid-counter.
    let name = out
        .file_name()
        .and_then(|n| n.to_str())
        .ok_or("结果目录无效")?;
    let stem = name.rsplitn(6, '-').nth(5).unwrap_or(name);
    let edited =
        req.get("text").is_some() || req["drafts"].as_object().is_some_and(|d| !d.is_empty());
    let kind = if edited { "校订稿" } else { "识别结果" };
    let Some(mut dest) = rfd::FileDialog::new()
        .set_title(format!("另存整份{kind}"))
        .add_filter(label, &[ext])
        .set_file_name(format!("{stem}-{kind}.{ext}"))
        .save_file()
    else {
        return Ok(V::Null);
    };
    if dest.extension().is_none() {
        dest.set_extension(ext);
    }
    if !dest
        .extension()
        .and_then(|s| s.to_str())
        .is_some_and(|s| s.eq_ignore_ascii_case(ext))
        || !dest
            .file_name()
            .and_then(|s| s.to_str())
            .is_some_and(|s| !s.contains(':'))
    {
        return Err(format!("请使用 .{ext} 文件名"));
    }
    if ext == "docx" {
        word_to(base, out, &dest, req)?;
    } else {
        export_to(out, &dest, ext, req)?;
    }
    Ok(json!(dest))
}

// Use the Python standard library already bundled in both full packages. This
// process has no model or recognition state and never receives the source document.
fn word_to(base: &Path, out: &Path, dest: &Path, req: &V) -> Res<()> {
    use std::{
        os::windows::process::CommandExt,
        process::{Command, Stdio},
    };
    const WRITER: &str = include_str!(concat!(env!("OUT_DIR"), "/word_cmd.txt"));
    ordinary(out, true)?;
    let mut input = json!({"out":out});
    for key in ["drafts", "draft_formats", "layout_edits"] {
        if let Some(value) = req.get(key) {
            if !value.is_object() {
                return Err("分页校订格式错误".into());
            }
            input[key] = value.clone();
        }
    }
    let mut created = NewFiles::default();
    let file = created.create(dest)?;
    // Only the compiled-in script is executed. All page content passes via stdin.
    let mut child = Command::new(base.join("ppsv3-env/python.exe"))
        .current_dir(base)
        .args(["-I", "-B", "-S", "-X", "utf8", "-c", WRITER])
        .creation_flags(crate::NO_WINDOW)
        .stdin(Stdio::piped())
        .stdout(Stdio::from(file.try_clone().map_err(crate::err)?))
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("无法启动 Word 导出，请检查随包运行库：{e}"))?;
    let sent = {
        let mut pipe = BufWriter::new(child.stdin.take().expect("piped stdin"));
        serde_json::to_writer(&mut pipe, &input)
            .map_err(crate::err)
            .and_then(|_| pipe.flush().map_err(crate::err))
    };
    let output = child
        .wait_with_output()
        .map_err(|e| format!("读取 Word 导出结果失败：{e}"))?;
    if !output.status.success() {
        let error = String::from_utf8_lossy(&output.stderr);
        let hint: String = error
            .lines()
            .last()
            .unwrap_or("请核对识别结果与本地配图")
            .chars()
            .take(240)
            .collect();
        let hint = hint.strip_prefix("Word 导出失败：").unwrap_or(&hint);
        return Err(format!("Word 导出失败：{hint}"));
    }
    sent.map_err(|e| format!("无法传递校订稿：{e}"))?;
    file.sync_all()
        .map_err(|e| format!("无法保存 Word 文件：{e}"))?;
    if file.metadata().map_err(crate::err)?.len() < 22 {
        return Err("未生成有效的 Word 文件".into());
    }
    created.files.clear();
    Ok(())
}

// Reject symlinks, directory junctions and other reparse points in the result tree.
fn ordinary(path: &Path, directory: bool) -> Res<()> {
    let meta = path
        .symlink_metadata()
        .map_err(|e| format!("无法读取 {}：{e}", path.display()))?;
    let expected = if directory {
        meta.is_dir()
    } else {
        meta.is_file()
    };
    if meta.file_attributes() & 0x400 != 0 || !expected {
        return Err(format!("无法导出链接或特殊文件：{}", path.display()));
    }
    Ok(())
}

fn read_result(path: &Path) -> Res<String> {
    ordinary(path, false)?;
    fs::read_to_string(path).map_err(|e| format!("无法读取识别结果 {}：{e}", path.display()))
}

// Keep only one unedited page in memory while merging corrections, in recognition order.
fn document(out: &Path, ext: &str, req: &V, mut emit: impl FnMut(&str) -> Res<()>) -> Res<()> {
    if let Some(value) = req.get("text") {
        if req.get("drafts").is_some() {
            return Err("请只提供整份校订稿或分页校订内容之一".into());
        }
        return emit(value.as_str().ok_or("校订稿须为文本")?);
    }
    let drafts = req
        .get("drafts")
        .map(|v| v.as_object().ok_or("分页校订格式错误"))
        .transpose()?;
    let Some(drafts) = drafts.filter(|d| !d.is_empty()) else {
        return emit(&read_result(&out.join(format!("document.{ext}")))?);
    };
    let index: V = serde_json::from_str(&read_result(&out.join("index.json"))?)
        .map_err(|_| "无法解析页码索引")?;
    let pages = index.as_array().ok_or("页码索引无效")?;
    let mut pending: HashSet<_> = drafts.keys().map(String::as_str).collect();
    for (i, entry) in pages.iter().enumerate() {
        let n = entry["page"]
            .as_u64()
            .filter(|n| *n > 0)
            .ok_or("页码索引无效")?;
        let key = n.to_string();
        let original;
        let body = if let Some(draft) = drafts.get(&key) {
            if !pending.remove(key.as_str()) {
                return Err("页码索引重复".into());
            }
            draft.as_str().ok_or("校订页须为文本")?
        } else {
            let suffix = if ext == "md" { "md" } else { "raw.txt" };
            original = read_result(&out.join(format!("page-{n:05}.{suffix}")))?;
            // pdf_document.write appends one terminator to per-page files.
            original.strip_suffix('\n').unwrap_or(&original)
        };
        if ext == "md" {
            emit(&format!("<!-- PDF page {n} -->\n\n"))?;
            emit(body)?;
            emit("\n\n")?;
        } else {
            if i != 0 {
                emit("\x0c\n")?;
            }
            emit(body)?;
            emit("\n")?;
        }
    }
    if !pending.is_empty() {
        return Err("有校订页不在识别结果中，请核对页码".into());
    }
    Ok(())
}

// Only accept the exact local image names generated by pdf_document.rewrite_images.
// Neither a link target nor text from the index is ever joined directly to a path.
fn images(text: &str) -> impl Iterator<Item = String> + '_ {
    text.match_indices("images/page-")
        .filter_map(move |(start, _)| {
            let before = &text[..start];
            let end = if before.ends_with("](") {
                ')'
            } else if before.ends_with(" src=\"") {
                '"'
            } else if before.ends_with(" src='") {
                '\''
            } else {
                return None;
            };
            let path = &text[start + "images/".len()..];
            let (name, _) = path.split_once(end)?;
            let (page, number) = name
                .strip_prefix("page-")?
                .strip_suffix(".png")?
                .split_once('-')?;
            let page = page.parse::<u64>().ok()?;
            let number = number.parse::<u64>().ok()?;
            let safe = format!("page-{page:05}-{number:02}.png");
            (page != 0 && number != 0 && safe == name).then_some(safe)
        })
}

// All destinations are exclusive creates. Roll back only entries created by this export.
#[derive(Default)]
struct NewFiles {
    files: Vec<PathBuf>,
    directory: Option<PathBuf>,
}

impl NewFiles {
    fn create(&mut self, path: &Path) -> Res<File> {
        let file = File::create_new(path).map_err(|e| {
            if e.kind() == io::ErrorKind::AlreadyExists {
                "目标文件已存在，请使用新文件名或选择其他文件夹".to_owned()
            } else {
                format!("无法创建 {}：{e}", path.display())
            }
        })?;
        self.files.push(path.to_owned());
        Ok(file)
    }

    fn copy_images(&mut self, out: &Path, dest: &Path, names: HashSet<String>) -> Res<()> {
        if names.is_empty() {
            return Ok(());
        }
        let from = out.join("images");
        ordinary(&from, true)?;
        let to = dest.parent().ok_or("导出位置无效")?.join("images");
        match fs::create_dir(&to) {
            Ok(()) => self.directory = Some(to.clone()),
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => ordinary(&to, true)?,
            Err(e) => return Err(format!("无法创建配图文件夹：{e}")),
        }
        for name in names {
            let src = from.join(&name);
            let dst = to.join(&name);
            ordinary(&src, false)?;
            let mut image = File::open(&src).map_err(|e| format!("无法读取配图 {name}：{e}"))?;
            let mut header = [0; 8];
            if image.read_exact(&mut header).is_err() || &header != b"\x89PNG\r\n\x1a\n" {
                return Err(format!("配图 {name} 不是有效的 PNG 文件"));
            }
            if dst.exists() {
                ordinary(&dst, false)?;
                if src == dst || fs::read(&src).is_ok_and(|a| fs::read(&dst).is_ok_and(|b| a == b))
                {
                    continue;
                }
                return Err(format!("目标文件夹已有不同的配图 {name}，请另选文件夹"));
            }
            let mut copy = self.create(&dst)?;
            copy.write_all(&header)
                .and_then(|_| io::copy(&mut image, &mut copy))
                .map_err(|e| format!("无法保存配图 {name}：{e}"))?;
        }
        Ok(())
    }
}

impl Drop for NewFiles {
    fn drop(&mut self) {
        for path in &self.files {
            let _ = fs::remove_file(path);
        }
        if let Some(path) = &self.directory {
            let _ = fs::remove_dir(path);
        }
    }
}

fn export_to(out: &Path, dest: &Path, ext: &str, req: &V) -> Res<()> {
    ordinary(out, true)?;
    let mut created = NewFiles::default();
    let mut writer = BufWriter::new(created.create(dest)?);
    let mut names = HashSet::new();
    document(out, ext, req, |part| {
        if ext == "md" {
            names.extend(images(part));
        }
        writer
            .write_all(part.as_bytes())
            .map_err(|e| format!("无法写入文稿：{e}"))
    })?;
    writer.flush().map_err(|e| format!("无法保存文稿：{e}"))?;
    created.copy_images(out, dest, names)?;
    created.files.clear();
    created.directory = None;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn with_dirs(check: impl FnOnce(&Path, &Path)) {
        let root = std::env::temp_dir().join(format!("ling-export-{}", crate::stamp()));
        let out = root.join("识别结果");
        let target = root.join("另存");
        fs::create_dir(&root).unwrap();
        fs::create_dir(&out).unwrap();
        fs::create_dir(&target).unwrap();
        check(&out, &target);
        fs::remove_dir_all(root).unwrap();
    }

    // Optional on a clean build machine; run explicitly against each packaged interpreter.
    #[test]
    #[ignore = "requires CHEESE_TEST_APP pointing at an existing app directory"]
    fn word_exports_offline_and_rolls_back() {
        let base = PathBuf::from(std::env::var_os("CHEESE_TEST_APP").unwrap());
        with_dirs(|out, target| {
            fs::write(out.join("index.json"), br#"[{"page":7},{"page":4}]"#).unwrap();
            fs::write(
                out.join("page-00007.md"),
                "# 合成标题\n\n| 字 | 调 |\n|---|---|\n| 麻 | 35 |",
            )
            .unwrap();
            fs::write(out.join("page-00007.raw.txt"), "合成标题").unwrap();
            fs::write(out.join("page-00004.raw.txt"), "修订前").unwrap();
            fs::write(out.join("page-00004.md"), "修订前").unwrap();
            let target = target.join("图文 ɯ.docx");
            let req = json!({"drafts":{"4":"修订后 ɯ"},"draft_formats":{"4":"raw"}});
            word_to(&base, out, &target, &req).unwrap();
            let bytes = fs::read(&target).unwrap();
            assert!(
                bytes.starts_with(b"PK\x03\x04")
                    && bytes.windows(17).any(|s| s == b"word/document.xml")
            );
            assert!(word_to(&base, out, &target, &req).is_err());
            assert_eq!(fs::read(&target).unwrap(), bytes);
            let failed = target.with_file_name("失败后无残留.docx");
            fs::write(out.join("page-00004.md"), "![](images/page-00004-01.png)").unwrap();
            assert!(word_to(&base, out, &failed, &json!({})).is_err());
            assert!(!failed.exists());
        });
    }

    #[test]
    fn original_and_supplied_text_are_exact_and_never_overwrite() {
        with_dirs(|out, target| {
            let original = out.join("document.txt");
            let text = "首行 · ɯ\r\n\x0c\r\n尾行\r\n";
            fs::write(&original, text).unwrap();
            let file = target.join("全文.txt");
            export_to(out, &file, "txt", &json!({})).unwrap();
            assert_eq!(fs::read_to_string(&file).unwrap(), text);
            let req = json!({"text":"校订  \n"});
            assert!(export_to(out, &original, "txt", &req).is_err());
            assert!(export_to(out, &file, "txt", &req).is_err());
            assert_eq!(fs::read_to_string(&original).unwrap(), text);
            assert_eq!(fs::read_to_string(&file).unwrap(), text);
            let revised = target.join("校订.txt");
            export_to(out, &revised, "txt", &req).unwrap();
            assert_eq!(fs::read_to_string(revised).unwrap(), "校订  \n");
            let blank = target.join("空稿.txt");
            export_to(out, &blank, "txt", &json!({"text":""})).unwrap();
            assert_eq!(fs::metadata(blank).unwrap().len(), 0);
        });
    }

    #[test]
    fn drafts_follow_sparse_index_and_preserve_blank_edits() {
        with_dirs(|out, target| {
            fs::write(
                out.join("index.json"),
                json!([{"page":8},{"page":4},{"page":9}]).to_string(),
            )
            .unwrap();
            fs::write(out.join("page-00008.raw.txt"), "音标\n").unwrap();
            fs::write(out.join("page-00008.md"), "**音标**\n").unwrap();
            let req = json!({"drafts":{"9":"","4":"修订  \n第二行"}});
            let txt = target.join("校订.txt");
            export_to(out, &txt, "txt", &req).unwrap();
            assert_eq!(
                fs::read_to_string(txt).unwrap(),
                "音标\n\x0c\n修订  \n第二行\n\x0c\n\n"
            );
            let md = target.join("校订.md");
            export_to(out, &md, "md", &req).unwrap();
            assert_eq!(
                fs::read_to_string(md).unwrap(),
                concat!(
                    "<!-- PDF page 8 -->\n\n**音标**\n\n",
                    "<!-- PDF page 4 -->\n\n修订  \n第二行\n\n",
                    "<!-- PDF page 9 -->\n\n\n\n",
                )
            );
            let fail = target.join("校订失败.md");
            let unknown = json!({"drafts":{"4":"","9":"","6":"不应丢失"}});
            assert!(export_to(out, &fail, "md", &unknown).is_err());
            assert!(!fail.exists());
        });
    }

    #[test]
    fn only_generated_relative_png_links_are_copied() {
        let md = concat!(
            "![图](images/page-00002-01.png) <img src=\"images/page-00002-01.png\">",
            "![](../images/page-00002-02.png) ![](images/page-00002-03.png/../files.png)",
            "![](https://example.org/images/page-00002-04.png)",
            "<img src='file:///C:/images/page-00002-05.png'> ![](images/page-00002-06.png:stream)",
            "![](images/page-00002-07.png?x) ![](images/other.png)",
        );
        let png = b"\x89PNG\r\n\x1a\nbytes";
        with_dirs(|out, target| {
            fs::write(out.join("document.md"), md).unwrap();
            fs::create_dir(out.join("images")).unwrap();
            let name = "images/page-00002-01.png";
            fs::write(out.join(name), png).unwrap();
            let dest = target.join("书.md");
            export_to(out, &dest, "md", &json!({})).unwrap();
            assert_eq!(fs::read_to_string(dest).unwrap(), md);
            assert_eq!(fs::read(target.join(name)).unwrap(), png);
            export_to(out, &target.join("副本.md"), "md", &json!({})).unwrap();
            fs::write(target.join(name), "先前文件").unwrap();
            let failed = target.join("冲突.md");
            assert!(export_to(out, &failed, "md", &json!({})).is_err());
            assert!(!failed.exists());
            assert_eq!(fs::read_to_string(target.join(name)).unwrap(), "先前文件");
            assert_eq!(fs::read(out.join(name)).unwrap(), png);
        });
    }
}
