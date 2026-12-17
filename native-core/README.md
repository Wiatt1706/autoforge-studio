# Runfold Native Core (`native-core`)

AGPL-3.0-only Windows native sensory, UIA motor, low-level hook, and audio VAD core built with Rust.

## Crates

- `crates/runfold-win32`: Pure Rust Windows primitives with zero Python dependency:
  - `window`: Fast `EnumWindows` + DWM extended bounds + Runfold studio/overlay exclusion
  - `uia`: Single-pass `IUIAutomationCacheRequest` traversal + silent `InvokePattern`/`TogglePattern`/`SelectionItemPattern`/`ValuePattern`
  - `capture`: DXGI Desktop Duplication with automatic GDI `BitBlt` fallback, fast `sample_screen_luma` / `diff_luma_tiles` stability checker, 64-bit `dHash` frame-diff ring buffer, and pure-Rust JPEG encoding
  - `hooks`: GIL-free `WH_KEYBOARD_LL` / `WH_MOUSE_LL` emergency stop (`F12`) and physical intervention detection with deterministic thread queue initialization
  - `audio`: PCM16 energy + zero-crossing VAD utterance segmenter (`NativeVadSegmenter`), WAV encoder, and Win32 continuous microphone capture (`NativeVoiceListener`)
- `crates/runfold-py`: Thin ABI3 (`abi3-py310`, Python 3.10–3.14+) PyO3 extension exposing `runfold_native.create_sensory_motor()` matching Runfold's `SensoryMotorProvider` protocol.

## Build & Test

```powershell
# Run pure-Rust unit tests & lints
Push-Location native-core
cargo fmt --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test -p runfold-win32
Pop-Location

# Build & install into backend/.venv
Push-Location native-core
..\backend\.venv\Scripts\python.exe -m pip install maturin
..\backend\.venv\Scripts\maturin.exe develop --release
Pop-Location
```

Once installed in `backend/.venv`, Runfold automatically activates `runfold_native` at startup (verified via `GET /api/health` -> `"sensory_motor": {"backend": "runfold_native", "native": true}`), and cleanly falls back to `PythonSensoryMotor` if absent.
