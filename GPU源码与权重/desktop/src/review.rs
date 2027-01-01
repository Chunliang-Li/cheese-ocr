//! One revisioned, atomic sidecar per OCR result; never overwrite recognition files.
use crate::{err, json, stamp, Res, V};
use std::{fs, io::Write, os::windows::fs::MetadataExt, path::Path, sync::Mutex};

const LIMIT: u64 = 64 * 1024 * 1024;
const NAME: &str = "排版校订.json";
static WRITER: Mutex<()> = Mutex::new(());

fn validate(data: &V) -> Res<()> {
    if data["version"] != 1 || !data["revision"].is_u64() {
        return Err("校订稿版本无法识别，已保留原文件".into());
    }
    let pages = data["pages"].as_object().ok_or("校订页无效")?;
    let drafts = data["drafts"].as_object().ok_or("校订文本无效")?;
    let page_key = |s: &str| s.parse::<u64>().is_ok_and(|n| n > 0 && n.to_string() == s);
    for (number, page) in pages {
        if !page_key(number)
            || page["version"] != 1
            || !page["blocks"].is_array()
            || !["width", "height"]
                .iter()
                .all(|k| page[*k].as_f64().is_some_and(|n| n > 0. && n <= 1e7))
        {
            return Err("排版校订页结构有误".into());
        }
    }
    if !drafts.iter().all(|(k, s)| {
        s.is_string()
            && k.split_once('.').is_some_and(|(n, f)| {
                page_key(n) && matches!(f, "raw" | "md" | "paragraph" | "flow")
            })
    }) {
        return Err("校订文本格式有误".into());
    }
    Ok(())
}

pub(super) fn load(out: &Path) -> Res<V> {
    let meta = fs::symlink_metadata(out).map_err(err)?;
    if !meta.is_dir() || meta.file_attributes() & 0x400 != 0 {
        return Err("校订目录无效".into());
    }
    let path = out.join(NAME);
    match fs::symlink_metadata(&path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(V::Null),
        Err(e) => return Err(err(e)),
        Ok(m) if !m.is_file() || m.file_attributes() & 0x400 != 0 || m.len() > LIMIT => {
            return Err("校订稿不是普通文件或超过 64 MiB，已保留原文件".into())
        }
        _ => {}
    }
    let data: V = serde_json::from_slice(&fs::read(path).map_err(err)?)
        .map_err(|_| "无法读取已有校订稿，未覆盖原文件")?;
    validate(&data)?;
    Ok(data)
}

pub(super) fn save(out: &Path, mut data: V) -> Res<V> {
    let _guard = WRITER.lock().map_err(err)?;
    validate(&data)?;
    let old = load(out)?;
    let revision = old["revision"].as_u64().unwrap_or(0);
    if data["revision"].as_u64() != Some(revision) {
        return Err("已有较新的校订稿，未覆盖。请先另存本页文字。".into());
    }
    data["revision"] = json!(revision.checked_add(1).ok_or("校订版本异常")?);
    let bytes = serde_json::to_vec(&data).map_err(err)?;
    if bytes.len() as u64 > LIMIT {
        return Err("校订稿超过 64 MiB，请先导出文档".into());
    }
    let tmp = out.join(format!(".review-{}.tmp", stamp()));
    let mut file = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(&tmp)
        .map_err(err)?;
    let wrote = file.write_all(&bytes).and_then(|_| file.sync_all());
    drop(file);
    if let Err(e) = wrote.and_then(|_| fs::rename(&tmp, out.join(NAME))) {
        let _ = fs::remove_file(tmp);
        return Err(err(e));
    }
    Ok(data["revision"].clone())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn roundtrip_and_conflicts() {
        let d = std::env::temp_dir().join(format!("review-{}", stamp()));
        fs::create_dir(&d).unwrap();
        assert!(load(&d).unwrap().is_null());
        let mut a = json!({"version":1,"revision":0,"pages":{"3":{"version":1,"width":50,"height":90,"blocks":[]}},"drafts":{"3.raw":"ã ʨ"}});
        assert_eq!(save(&d, a.clone()).unwrap(), 1);
        assert!(save(&d, a.clone()).is_err());
        a["revision"] = json!(1);
        a["drafts"]["3.raw"] = json!("");
        assert_eq!(save(&d, a.clone()).unwrap(), 2);
        a["revision"] = json!(2);
        assert_eq!(load(&d).unwrap(), a);
        fs::write(d.join(NAME), b"invalid").unwrap();
        assert!(save(&d, a).is_err());
        assert_eq!(fs::read(d.join(NAME)).unwrap(), b"invalid");
        fs::remove_file(d.join(NAME)).unwrap();
        fs::remove_dir(d).unwrap();
    }
}
