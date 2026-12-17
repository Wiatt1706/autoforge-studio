//! Runfold native Windows sensory, UIA motor, input-hook, and VAD core.
//!
//! All `unsafe` Win32/COM boundaries are encapsulated inside this crate with explicit
//! RAII ownership guards (`ComScope`, GDI/DC drop guards, and thread-scoped hooks).

pub mod audio;
pub mod capture;
pub mod hooks;
pub mod uia;
pub mod window;

use thiserror::Error;

#[derive(Debug, Error)]
pub enum NativeError {
    #[error("Windows API error: {0}")]
    Win32(String),

    #[error("Unsupported in silent background mode: {0}")]
    SilentUnsupported(String),

    #[error("Control or window not found: {0}")]
    NotFound(String),

    #[error("Image encode error: {0}")]
    Image(String),
}

pub type Result<T> = std::result::Result<T, NativeError>;

#[cfg(windows)]
pub(crate) struct ComScope {
    should_uninit: bool,
}

#[cfg(windows)]
impl ComScope {
    /// Initialize COM for the calling thread in MTA mode, tolerating an already-initialized STA thread.
    pub(crate) fn init() -> Result<Self> {
        use windows::Win32::Foundation::RPC_E_CHANGED_MODE;
        use windows::Win32::System::Com::{CoInitializeEx, COINIT_MULTITHREADED};

        // SAFETY: `CoInitializeEx` initializes COM on the current thread; we uninitialize on Drop only if S_OK/S_FALSE.
        let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
        if hr.is_ok() {
            Ok(Self {
                should_uninit: true,
            })
        } else if hr == RPC_E_CHANGED_MODE {
            Ok(Self {
                should_uninit: false,
            })
        } else {
            Err(NativeError::Win32(format!("CoInitializeEx failed: {hr:?}")))
        }
    }
}

#[cfg(windows)]
impl Drop for ComScope {
    fn drop(&mut self) {
        if self.should_uninit {
            // SAFETY: Paired with successful `CoInitializeEx` on the same thread.
            unsafe {
                windows::Win32::System::Com::CoUninitialize();
            }
        }
    }
}

#[cfg(windows)]
pub fn ensure_dpi_aware() {
    use windows::Win32::UI::HiDpi::{
        SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
    };
    // SAFETY: Process-wide opt-in to Per-Monitor DPI Awareness V2; harmless if already set.
    unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    }
}

#[cfg(not(windows))]
pub fn ensure_dpi_aware() {}
