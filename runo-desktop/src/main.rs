#![cfg_attr(windows, windows_subsystem = "windows")]

use std::os::windows::io::{FromRawHandle, OwnedHandle};
use std::sync::atomic::{AtomicBool, Ordering};
use tauri::{
    utils::config::FrontendDist, webview::NewWindowResponse, Manager, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder,
};

static READY: AtomicBool = AtomicBool::new(false);

// The OS releases the last handle on exit, including after a crash. Allow
// independent development and packaged backends to use their own ports.
fn instance(port: u16) -> Option<OwnedHandle> {
    use windows_sys::Win32::{
        Foundation::{GetLastError, ERROR_ALREADY_EXISTS},
        System::Threading::CreateMutexW,
    };
    let id: Vec<_> = format!("Local\\Runfold.Runo.{port}\0")
        .encode_utf16()
        .collect();
    // SAFETY: id is NUL-terminated and the returned handle is uniquely owned.
    unsafe {
        let handle = CreateMutexW(std::ptr::null(), 0, id.as_ptr());
        if handle.is_null() {
            std::process::exit(5);
        }
        let exists = GetLastError() == ERROR_ALREADY_EXISTS;
        let owned = OwnedHandle::from_raw_handle(handle);
        (!exists).then_some(owned)
    }
}

#[tauri::command]
fn quit(app: tauri::AppHandle) {
    app.exit(if READY.load(Ordering::Acquire) { 0 } else { 4 });
}

// Only the dock receives mouse input. Do not expand the hit region for shadows.
#[tauri::command]
async fn clip(window: WebviewWindow, rect: [i32; 5]) -> Result<(), String> {
    use windows_sys::Win32::Graphics::Gdi::{CreateRoundRectRgn, DeleteObject, SetWindowRgn};
    let [x, y, right, bottom, diameter] = rect;
    if right <= x || bottom <= y || diameter < 1 {
        return Err("Invalid dock geometry".into());
    }
    let hwnd = window.hwnd().map_err(|e| e.to_string())?;
    // SAFETY: SetWindowRgn takes ownership only on success. GDI excludes
    // the right/bottom endpoints of the rounded rectangle.
    unsafe {
        let region = CreateRoundRectRgn(x, y, right + 1, bottom + 1, diameter, diameter);
        if region.is_null() {
            return Err("Could not create region".into());
        }
        if SetWindowRgn(hwnd.0, region, 1) == 0 {
            DeleteObject(region);
            return Err("Could not clip window".into());
        }
    }
    if !READY.swap(true, Ordering::AcqRel) {
        if std::env::args().any(|arg| arg == "--smoke-test") {
            let app = window.app_handle();
            app.exit(if app.webview_windows().len() == 1 {
                0
            } else {
                2
            });
        } else {
            window.show().map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

fn main() {
    let port: u16 = std::env::var("AUTOFORGE_PORT")
        .unwrap_or_else(|_| "18766".into())
        .parse()
        .expect("Invalid Runfold port");
    let Some(_instance) = instance(port) else {
        std::process::exit(6);
    };
    let url = tauri::Url::parse(&format!("http://127.0.0.1:{port}/?runo=1")).unwrap();
    let mut context = tauri::generate_context!();
    context.config_mut().build.frontend_dist = Some(FrontendDist::Url(url.clone()));

    // No invisible orphan if Studio is down or the installed UI predates Runo.
    std::thread::spawn(|| {
        std::thread::sleep(std::time::Duration::from_secs(20));
        if !READY.load(Ordering::Acquire) {
            std::process::exit(3);
        }
    });
    tauri::Builder::default()
        .setup(move |app| {
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url.clone()))
                .title("Runo")
                .visible(false)
                .focused(false)
                .decorations(false)
                .transparent(true)
                .shadow(false)
                .resizable(false)
                .always_on_top(true)
                .on_navigation(move |next| *next == url)
                .on_new_window(|_, _| NewWindowResponse::Deny)
                .build()?;
            if let Some(monitor) = window.current_monitor()? {
                let area = monitor.work_area();
                window.set_position(area.position)?;
                window.set_size(area.size)?;
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![clip, quit])
        .run(context)
        .expect("Runo failed to start");
}
