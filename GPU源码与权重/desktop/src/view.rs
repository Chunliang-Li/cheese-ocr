//! Render trusted static desktop components in Rust. OCR data never enters the template.
use std::fmt::Write;
const ICONS:&[(&str,&str)]=&[
    ("work", "M4 3h7a4 4 0 0 1 4 4v14a4 4 0 0 0-4-3H4z M15 7a4 4 0 0 1 4-4h2v15h-2a4 4 0 0 0-4 3 M8 8h3 M8 12h3"),
    ("clip", "M3 9V5a2 2 0 0 1 2-2h4 M15 3h4a2 2 0 0 1 2 2v4 M21 15v4a2 2 0 0 1-2 2h-4 M9 21H5a2 2 0 0 1-2-2v-4 M7 12h10 M12 7v10"),
    ("codes", "M3 3h6v6H3z M15 3h6v6h-6z M3 15h6v6H3z M15 15h2v2h-2z M21 14v4 M14 21h4 M21 21h.1 M12 3v2 M3 12h2 M9 12h3v2"),
    ("history", "M4 10a8.6 8.6 0 1 1 1 7 M4 4v6h6 M12 7v6l4 2"),
    ("settings", "M4 7h3m5 0h8M4 17h8m5 0h3 M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0 M17 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0"),
    ("paper", "M5 3h9l5 5v13H5z M14 3v6h5 M9 13h6 M9 17h5"),
    ("folder", "M3 18V5h7l2 3h9v3 M3 18l3-7h16l-3 8H3z"),
    ("plus", "M5 12h14M12 5v14"),
    ("play", "M7 4l13 8-13 8z"),
    ("pause", "M8 5v14M16 5v14"),
    ("stop", "M6 6h12v12H6z"),
    ("down", "M4 16v4h16v-4 M12 3v12m-5-5 5 5 5-5"),
    ("next", "M9 5l7 7-7 7"),
    ("back", "M15 5l-7 7 7 7"),
    ("copy", "M9 9h11v12H9z M5 16H3V3h12v2"),
    ("paste", "M8 5H5v16h14V5h-3 M8 3h8v4H8z M9 12h6 M9 16h4"),
    ("close", "M6 6l12 12M6 18 18 6"),
    ("minus", "M5 12h14"),
    ("cursor", "M3 3l14 7-6 2 5 7-3 2-5-7-3 5z"),
    ("open", "M13 4h7v7m0-7L10 14 M10 5H4v15h15v-6"),
    ("mask", "M3 6V3h3 M10 3h4 M18 3h3v3 M21 10v4 M21 18v3h-3 M14 21h-4 M6 21H3v-3 M3 14v-4 M8 12h8"),
    ("check", "M4 12l5 5L20 6"),
    ("clear", "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15 M10 10v7m4-7v7"),
    ("redo", "M3 10a9 9 0 1 1 2 8 M3 3v7h7"),
    ("img", "M3 4h18v16H3z M3 16l5-5 5 5 3-3 5 5 M16 9a1.5 1.5 0 1 0 0 .1"),
    ("type", "M4 7V4h16v3 M12 4v16 M8 20h8"),
    ("list", "M9 6h11M9 12h11M9 18h11M4 6h.1M4 12h.1M4 18h.1"),
    ("fit", "M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5M9 9h6v6H9z"),
    ("safe", "M12 3l8 3v5q0 7-8 10-8-3-8-10V6z M8 12l3 3 5-6"),
    ("edit", "M15 5l4 4m-1-6 3 3-13 13-5 2 2-5z M13 21h8"),
    ("guide", "M12 6C9 3 6 3 2 4v15c4-1 7-1 10 2 3-3 6-3 10-2V4c-4-1-7-1-10 2v15 M5 8h4m-4 4h3m7-3 1 1 3-3"),
    ("heart", "M12 20.5 4 13C-1 8 3 2 8 4c1.7.5 2.8 1.7 4 3 1.2-1.3 2.3-2.5 4-3 5-2 9 4 4 9Z"),
    ("star", "m12 2.5 3 6.1 6.7 1-4.9 4.7 1.2 6.6-6-3.1-6 3.1 1.2-6.6-4.9-4.7 6.7-1z"),
];
pub fn render() -> String {
    let mut symbols = String::from(r#"<svg class="sprite" aria-hidden="true"><defs>"#);
    for &(k, path) in ICONS {
        let _ = write!(
            symbols,
            r#"<symbol viewBox="0 0 24 24" id="i-{k}"><path d="{path}"/></symbol>"#
        );
    }
    symbols.push_str("</defs></svg>");
    let mut nav = String::new();
    for (k, name) in [
        ("work", "文档识别"),
        ("clip", "截图识别"),
        ("codes", "码图"),
        ("history", "识别记录"),
    ] {
        let _ = write!(
            nav,
            r#"<button data-tab="{k}">@{k}@<span>{name}</span></button>"#
        );
    }
    let mut types = String::new();
    for t in [
        "QRCode",
        "Code128",
        "Code39",
        "Code93",
        "EAN13",
        "EAN8",
        "UPCA",
        "ITF",
        "Codabar",
        "DataMatrix",
        "PDF417",
        "Aztec",
    ] {
        let _ = write!(types, "<option>{t}</option>");
    }
    // Reuse the standalone manual without enabling frames or loading untrusted markup.
    let manual = include_str!("../ui/help.html")
        .split_once("<body>")
        .and_then(|(_, body)| body.split_once("</body>"))
        .expect("manual body")
        .0;
    let mut markup = include_str!("panel.html")
        .replace("{{manual}}", manual)
        .replace("{{nav}}", &nav)
        .replace("{{types}}", &types);
    for &(k, _) in ICONS {
        markup = markup.replace(
            &format!("@{k}@"),
            &format!(r##"<svg class="ic" aria-hidden="true"><use href="#i-{k}"/></svg>"##),
        );
    }
    symbols + &markup
}
