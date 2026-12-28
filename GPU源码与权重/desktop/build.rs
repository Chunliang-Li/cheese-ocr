fn main() {
    println!("cargo:rerun-if-changed=ui");
    println!("cargo:rerun-if-changed=src/panel.html");
    println!("cargo:rerun-if-changed=icons/app.ico");
    tauri_build::build()
}
