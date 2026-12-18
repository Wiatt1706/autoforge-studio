fn main() {
    // Recent WinLibs adds default-manifest.o at link time. Tauri already
    // embeds a Common Controls v6 manifest. Keep only the Tauri manifest.
    if std::env::var("TARGET").is_ok_and(|s| s.ends_with("windows-gnu")) {
        let gcc = std::env::var_os("RUSTC_LINKER").unwrap_or_else(|| "gcc".into());
        if let Ok(output) = std::process::Command::new(gcc).arg("-dumpspecs").output() {
            let specs = String::from_utf8_lossy(&output.stdout);
            let mut lines = specs.lines();
            if lines.any(|line| line == "*endfile:") {
                let endfile = lines.next().unwrap_or_default();
                let default = "%{!shared:%:if-exists(default-manifest.o%s)}";
                if endfile.contains(default) {
                    let path = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap())
                        .join("runo.specs");
                    std::fs::write(
                        &path,
                        format!("*endfile:\n{}\n\n", endfile.replace(default, "")),
                    )
                    .expect("write local linker specs");
                    println!("cargo:rustc-link-arg=-specs={}", path.display());
                }
            }
        }
    }
    tauri_build::build()
}
