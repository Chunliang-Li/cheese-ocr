fn main() {
    use base64::{engine::general_purpose::STANDARD, Engine};
    // Keep only compiled-in code on the command line. Page data stays on stdin.
    println!("cargo:rerun-if-changed=src/word_export.py");
    let py = std::fs::read("src/word_export.py").expect("read bundled Word writer");
    let payload = STANDARD.encode(miniz_oxide::deflate::compress_to_vec_zlib(&py, 8));
    let cmd = format!("import base64,zlib;exec(zlib.decompress(base64.b64decode('{payload}'))) ");
    assert!(cmd.len() < 30000, "Word writer exceeds Windows command-line budget");
    let out = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
    std::fs::write(out.join("word_cmd.txt"), cmd).expect("write bundled Word writer");
    println!("cargo:rerun-if-changed=ui");
    println!("cargo:rerun-if-changed=src/panel.html");
    println!("cargo:rerun-if-changed=icons/app.ico");
    println!("cargo:rerun-if-changed=updater");
    let compiler = std::path::PathBuf::from(std::env::var_os("SystemRoot").unwrap())
        .join(r"Microsoft.NET/Framework64/v4.0.30319/csc.exe");
    let setup = out.join("cheese-ocr-Windows-Setup.exe");
    let status = std::process::Command::new(compiler)
        .args(["/nologo", "/codepage:65001", "/utf8output", "/platform:x64", "/optimize+",
               "/target:winexe", "/r:System.Runtime.Serialization.dll", "/r:System.IO.Compression.dll"])
        .arg(format!("/out:{}", setup.display()))
        .arg(r"/win32icon:icons\app.ico")
        .args([r"updater\Installer.cs", r"updater\Setup.cs"])
        .status().expect(".NET Framework 4.8 csc.exe");
    assert!(status.success(), "Windows setup build failed");
    println!("cargo:warning=Ship the matching installer: {}", setup.display());
    tauri_build::build()
}
