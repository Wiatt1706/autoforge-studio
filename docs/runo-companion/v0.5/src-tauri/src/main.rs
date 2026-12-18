#![cfg_attr(windows, windows_subsystem = "windows")]

use tauri::{Manager, WebviewWindow};

#[tauri::command]
fn quit(app: tauri::AppHandle) {
    app.exit(if smoke() { 4 } else { 0 });
}

// The only native window spans the work area. Restrict its visible and hit-test
// regions to the current shell and any mock execution elements, in physical px.
#[tauri::command]
async fn clip(window: WebviewWindow, rects: Vec<[i32; 5]>) -> Result<(), String> {
    #[cfg(windows)]
    {
        use windows_sys::Win32::Graphics::Gdi::{
            CombineRgn, CreateRectRgn, CreateRoundRectRgn, DeleteObject, SetWindowRgn, RGN_OR,
        };
        if rects.is_empty() || rects.len() > 5 {
            return Err("Invalid shape".into());
        }
        let hwnd = window.hwnd().map_err(|e| e.to_string())?;
        // SAFETY: Every temporary GDI handle is owned by this command. Windows
        // takes ownership of the combined region only on successful SetWindowRgn.
        unsafe {
            let combined = CreateRectRgn(0, 0, 0, 0);
            if combined.is_null() {
                return Err("Region unavailable".into());
            }
            for [x, y, right, bottom, diameter] in rects {
                let r = CreateRoundRectRgn(x, y, right, bottom, diameter, diameter);
                if r.is_null() {
                    DeleteObject(combined);
                    return Err("Invalid rectangle".into());
                }
                let ok = CombineRgn(combined, combined, r, RGN_OR);
                DeleteObject(r);
                if ok == 0 {
                    DeleteObject(combined);
                    return Err("Combining regions failed".into());
                }
            }
            if SetWindowRgn(hwnd.0, combined, 1) == 0 {
                DeleteObject(combined);
                return Err("Window clipping failed".into());
            }
        }
    }
    if smoke() {
        let app = window.app_handle();
        eprintln!("Runo smoke: window region applied");
        app.exit(if app.webview_windows().len() == 1 {
            0
        } else {
            2
        });
        return Ok(());
    }
    if !window.is_visible().map_err(|e| e.to_string())? {
        window.show().map_err(|e| e.to_string())?;
    }
    Ok(())
}

fn smoke() -> bool {
    std::env::args().any(|arg| arg == "--smoke-test")
}

fn main() {
    if smoke() {
        eprintln!("Runo smoke: starting");
        std::thread::spawn(|| {
            std::thread::sleep(std::time::Duration::from_secs(15));
            eprintln!("Runo smoke: timeout");
            std::process::exit(3);
        });
    }
    tauri::Builder::default()
        .setup(|app| {
            if smoke() {
                eprintln!("Runo smoke: webview ready");
            }
            let window = app.get_webview_window("main").expect("missing main window");
            #[cfg(windows)]
            if let Some(monitor) = window.current_monitor()? {
                let area = monitor.work_area();
                window.set_position(area.position)?;
                window.set_size(area.size)?;
                window.set_always_on_top(true)?;
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![clip, quit])
        .run(tauri::generate_context!())
        .expect("Runo preview failed");
}
