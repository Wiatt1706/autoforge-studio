//! Low-latency audio capture, VAD utterance segmentation, and WAV encoding.

use crate::{NativeError, Result};
use serde::{Deserialize, Serialize};
use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::thread;

#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct VadConfig {
    pub rms_threshold: f32,
    pub min_zcr: f32,
    pub max_zcr: f32,
}

impl Default for VadConfig {
    fn default() -> Self {
        Self {
            rms_threshold: 0.015,
            min_zcr: 0.01,
            max_zcr: 0.45,
        }
    }
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct VadFrameResult {
    pub is_speech: bool,
    pub rms: f32,
    pub zcr: f32,
}

/// Evaluate a 16-bit PCM mono frame for speech activity before forwarding to streaming ASR/Realtime APIs.
pub fn analyze_pcm16_frame(samples: &[i16], cfg: VadConfig) -> VadFrameResult {
    if samples.is_empty() {
        return VadFrameResult {
            is_speech: false,
            rms: 0.0,
            zcr: 0.0,
        };
    }
    let mut sum_sq: f64 = 0.0;
    let mut crossings: usize = 0;
    let mut prev_pos = samples[0] >= 0;

    for (idx, &s) in samples.iter().enumerate() {
        let norm = (s as f64) / 32768.0;
        sum_sq += norm * norm;
        if idx > 0 {
            let cur_pos = s >= 0;
            if cur_pos != prev_pos {
                crossings += 1;
                prev_pos = cur_pos;
            }
        }
    }
    let rms = (sum_sq / samples.len() as f64).sqrt() as f32;
    let zcr = if samples.len() > 1 {
        (crossings as f32) / ((samples.len() - 1) as f32)
    } else {
        0.0
    };
    let is_speech = rms >= cfg.rms_threshold && zcr >= cfg.min_zcr && zcr <= cfg.max_zcr;
    VadFrameResult {
        is_speech,
        rms,
        zcr,
    }
}

/// Encode signed 16-bit mono PCM samples into an in-memory standard 44-byte RIFF/WAVE payload.
pub fn encode_pcm16_wav(samples: &[i16], sample_rate: u32) -> Vec<u8> {
    let rate = sample_rate.max(8000);
    let data_len = (samples.len() * 2) as u32;
    let riff_len = 36u32.saturating_add(data_len);
    let byte_rate = rate.saturating_mul(2);
    let mut out = Vec::with_capacity(44 + data_len as usize);

    out.extend_from_slice(b"RIFF");
    out.extend_from_slice(&riff_len.to_le_bytes());
    out.extend_from_slice(b"WAVE");
    out.extend_from_slice(b"fmt ");
    out.extend_from_slice(&16u32.to_le_bytes()); // Subchunk1Size (PCM)
    out.extend_from_slice(&1u16.to_le_bytes()); // AudioFormat (1 = PCM)
    out.extend_from_slice(&1u16.to_le_bytes()); // NumChannels (mono)
    out.extend_from_slice(&rate.to_le_bytes());
    out.extend_from_slice(&byte_rate.to_le_bytes());
    out.extend_from_slice(&2u16.to_le_bytes()); // BlockAlign
    out.extend_from_slice(&16u16.to_le_bytes()); // BitsPerSample
    out.extend_from_slice(b"data");
    out.extend_from_slice(&data_len.to_le_bytes());
    for &s in samples {
        out.extend_from_slice(&s.to_le_bytes());
    }
    out
}

#[derive(Debug, Clone)]
pub enum VoiceEvent {
    SpeechStart {
        rms: f32,
    },
    UtteranceReady {
        wav_bytes: Vec<u8>,
        duration_ms: u32,
        peak_rms: f32,
    },
    Error {
        message: String,
    },
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct SegmenterConfig {
    pub sample_rate: u32,
    pub vad: VadConfig,
    pub onset_frames: usize,
    pub hangover_frames: usize,
    pub min_speech_frames: usize,
    pub max_utterance_frames: usize,
    pub preroll_frames: usize,
}

impl Default for SegmenterConfig {
    fn default() -> Self {
        Self {
            sample_rate: 16_000,
            vad: VadConfig::default(),
            onset_frames: 2,
            hangover_frames: 22,
            min_speech_frames: 6,
            max_utterance_frames: 500,
            preroll_frames: 3,
        }
    }
}

/// Pure-Rust VAD utterance state machine with onset hysteresis, pre-roll, and hangover segmentation.
pub struct VadUtteranceSegmenter {
    cfg: SegmenterConfig,
    preroll: VecDeque<Vec<i16>>,
    pending_onset: Vec<Vec<i16>>,
    pending_peak_rms: f32,
    active_samples: Vec<i16>,
    in_speech: bool,
    speech_frames: usize,
    silence_frames: usize,
    total_active_frames: usize,
    peak_rms: f32,
}

impl VadUtteranceSegmenter {
    pub fn new(cfg: SegmenterConfig) -> Self {
        let cap = cfg.preroll_frames.max(1);
        Self {
            cfg,
            preroll: VecDeque::with_capacity(cap),
            pending_onset: Vec::new(),
            pending_peak_rms: 0.0,
            active_samples: Vec::new(),
            in_speech: false,
            speech_frames: 0,
            silence_frames: 0,
            total_active_frames: 0,
            peak_rms: 0.0,
        }
    }

    pub fn is_speaking(&self) -> bool {
        self.in_speech
    }

    fn finalize_utterance(&mut self, events: &mut Vec<VoiceEvent>) {
        if self.speech_frames >= self.cfg.min_speech_frames && !self.active_samples.is_empty() {
            let duration_ms = ((self.active_samples.len() as u64 * 1000)
                / (self.cfg.sample_rate.max(8000) as u64)) as u32;
            let wav_bytes = encode_pcm16_wav(&self.active_samples, self.cfg.sample_rate);
            events.push(VoiceEvent::UtteranceReady {
                wav_bytes,
                duration_ms,
                peak_rms: self.peak_rms,
            });
        }
        self.active_samples.clear();
        self.in_speech = false;
        self.speech_frames = 0;
        self.silence_frames = 0;
        self.total_active_frames = 0;
        self.peak_rms = 0.0;
    }

    pub fn push_frame(&mut self, frame: &[i16]) -> Vec<VoiceEvent> {
        let mut events = Vec::new();
        if frame.is_empty() {
            return events;
        }
        let res = analyze_pcm16_frame(frame, self.cfg.vad);

        if !self.in_speech {
            if res.is_speech {
                self.pending_onset.push(frame.to_vec());
                self.pending_peak_rms = self.pending_peak_rms.max(res.rms);
                if self.pending_onset.len() >= self.cfg.onset_frames.max(1) {
                    self.in_speech = true;
                    self.silence_frames = 0;
                    self.speech_frames = self.pending_onset.len();
                    self.peak_rms = self.pending_peak_rms;
                    for pre in self.preroll.drain(..) {
                        self.active_samples.extend_from_slice(&pre);
                        self.total_active_frames += 1;
                    }
                    for on in self.pending_onset.drain(..) {
                        self.active_samples.extend_from_slice(&on);
                        self.total_active_frames += 1;
                    }
                    self.pending_peak_rms = 0.0;
                    events.push(VoiceEvent::SpeechStart { rms: self.peak_rms });
                }
            } else {
                // Any single noisy impulse rolls cleanly into pre-roll if it fades right away.
                for dropped in self.pending_onset.drain(..) {
                    if self.cfg.preroll_frames > 0 {
                        if self.preroll.len() >= self.cfg.preroll_frames {
                            self.preroll.pop_front();
                        }
                        self.preroll.push_back(dropped);
                    }
                }
                self.pending_peak_rms = 0.0;
                if self.cfg.preroll_frames > 0 {
                    if self.preroll.len() >= self.cfg.preroll_frames {
                        self.preroll.pop_front();
                    }
                    self.preroll.push_back(frame.to_vec());
                }
            }
            return events;
        }

        self.active_samples.extend_from_slice(frame);
        self.total_active_frames += 1;
        if res.is_speech {
            self.speech_frames += 1;
            self.silence_frames = 0;
            self.peak_rms = self.peak_rms.max(res.rms);
        } else {
            self.silence_frames += 1;
        }

        if self.silence_frames >= self.cfg.hangover_frames.max(1)
            || self.total_active_frames >= self.cfg.max_utterance_frames.max(10)
        {
            self.finalize_utterance(&mut events);
        }
        events
    }

    pub fn flush(&mut self) -> Vec<VoiceEvent> {
        let mut events = Vec::new();
        self.pending_onset.clear();
        self.pending_peak_rms = 0.0;
        if self.in_speech {
            self.finalize_utterance(&mut events);
        }
        events
    }
}

#[cfg(windows)]
pub fn audio_input_device_count() -> u32 {
    // SAFETY: `waveInGetNumDevs` takes no arguments and returns count of active waveform input devices.
    unsafe { windows::Win32::Media::Audio::waveInGetNumDevs() }
}

#[cfg(not(windows))]
pub fn audio_input_device_count() -> u32 {
    0
}

#[cfg(windows)]
mod cap {
    use super::*;
    use std::ffi::c_void;
    use windows::Win32::Foundation::{CloseHandle, HANDLE, WAIT_OBJECT_0};
    use windows::Win32::Media::Audio::{
        waveInAddBuffer, waveInClose, waveInOpen, waveInPrepareHeader, waveInReset, waveInStart,
        waveInStop, waveInUnprepareHeader, CALLBACK_EVENT, HWAVEIN, WAVEFORMATEX, WAVEHDR,
        WAVE_MAPPER,
    };
    use windows::Win32::System::Threading::{CreateEventW, SetEvent, WaitForSingleObject};

    const FRAME_SAMPLES: usize = 480; // 30 ms @ 16 kHz
    const BUFFER_BYTES: usize = FRAME_SAMPLES * 2;
    const NUM_BUFFERS: usize = 4;
    const WAVE_PCM_FORMAT: u16 = 1;
    const WHDR_DONE_FLAG: u32 = 0x0000_0001;

    struct WaveInGuard {
        hwi: HWAVEIN,
        event: HANDLE,
        headers: Vec<WAVEHDR>,
    }

    impl Drop for WaveInGuard {
        fn drop(&mut self) {
            // SAFETY: Tear down active Win32 waveIn handle only after resetting buffers.
            unsafe {
                let _ = waveInStop(self.hwi);
                let _ = waveInReset(self.hwi);
                let hdr_size = std::mem::size_of::<WAVEHDR>() as u32;
                for hdr in &mut self.headers {
                    let _ = waveInUnprepareHeader(self.hwi, hdr, hdr_size);
                }
                let _ = waveInClose(self.hwi);
                if !self.event.is_invalid() {
                    let _ = CloseHandle(self.event);
                }
            }
        }
    }

    pub struct NativeVoiceListener {
        running: Arc<AtomicBool>,
        stop_event_raw: usize,
        rx: Mutex<mpsc::Receiver<VoiceEvent>>,
        thread: Option<thread::JoinHandle<()>>,
    }

    impl NativeVoiceListener {
        pub fn start(cfg: SegmenterConfig) -> Result<Self> {
            if audio_input_device_count() == 0 {
                return Err(NativeError::Win32("No audio input device available".into()));
            }
            let running = Arc::new(AtomicBool::new(true));
            let running_bg = running.clone();
            let (tx, rx) = mpsc::channel::<VoiceEvent>();
            let (ready_tx, ready_rx) = mpsc::channel::<std::result::Result<usize, String>>();

            let handle = thread::spawn(move || {
                // SAFETY: Creating auto-reset event + Win32 waveIn stream inside dedicated listener thread.
                let event = match unsafe { CreateEventW(None, false, false, None) } {
                    Ok(h) if !h.is_invalid() => h,
                    Ok(_) | Err(_) => {
                        let _ = ready_tx.send(Err("CreateEventW failed".into()));
                        return;
                    }
                };
                let event_raw = event.0 as usize;

                let wfx = WAVEFORMATEX {
                    wFormatTag: WAVE_PCM_FORMAT,
                    nChannels: 1,
                    nSamplesPerSec: cfg.sample_rate.max(8000),
                    nAvgBytesPerSec: cfg.sample_rate.max(8000) * 2,
                    nBlockAlign: 2,
                    wBitsPerSample: 16,
                    cbSize: 0,
                };
                let mut hwi = HWAVEIN::default();
                let open_rc = unsafe {
                    waveInOpen(
                        Some(&mut hwi),
                        WAVE_MAPPER,
                        &wfx,
                        event_raw,
                        0,
                        CALLBACK_EVENT,
                    )
                };
                if open_rc != 0 {
                    unsafe {
                        let _ = CloseHandle(event);
                    }
                    let _ = ready_tx.send(Err(format!("waveInOpen failed with code {open_rc}")));
                    return;
                }

                let mut buffers: Vec<Box<[u8; BUFFER_BYTES]>> = (0..NUM_BUFFERS)
                    .map(|_| Box::new([0u8; BUFFER_BYTES]))
                    .collect();
                let mut headers: Vec<WAVEHDR> = buffers
                    .iter_mut()
                    .map(|buf| WAVEHDR {
                        lpData: windows::core::PSTR(buf.as_mut_ptr()),
                        dwBufferLength: BUFFER_BYTES as u32,
                        ..Default::default()
                    })
                    .collect();

                let hdr_size = std::mem::size_of::<WAVEHDR>() as u32;
                for hdr in &mut headers {
                    let prep = unsafe { waveInPrepareHeader(hwi, hdr, hdr_size) };
                    let add = unsafe { waveInAddBuffer(hwi, hdr, hdr_size) };
                    if prep != 0 || add != 0 {
                        let _guard = WaveInGuard {
                            hwi,
                            event,
                            headers,
                        };
                        let _ = ready_tx.send(Err(format!(
                            "waveIn buffer setup failed: prep={prep} add={add}"
                        )));
                        return;
                    }
                }

                let mut guard = WaveInGuard {
                    hwi,
                    event,
                    headers,
                };
                let start_rc = unsafe { waveInStart(hwi) };
                if start_rc != 0 {
                    let _ = ready_tx.send(Err(format!("waveInStart failed with code {start_rc}")));
                    return;
                }

                let _ = ready_tx.send(Ok(event_raw));
                let mut seg = VadUtteranceSegmenter::new(cfg);

                while running_bg.load(Ordering::Acquire) {
                    let wait_rc = unsafe { WaitForSingleObject(guard.event, 80) };
                    if wait_rc != WAIT_OBJECT_0 && !running_bg.load(Ordering::Acquire) {
                        break;
                    }
                    for (idx, hdr) in guard.headers.iter_mut().enumerate() {
                        if (hdr.dwFlags & WHDR_DONE_FLAG) != 0 {
                            let bytes_rec = (hdr.dwBytesRecorded as usize).min(BUFFER_BYTES);
                            let sample_count = bytes_rec / 2;
                            let buf = &buffers[idx];
                            let mut samples = Vec::with_capacity(sample_count);
                            for chunk in buf[..sample_count * 2].as_chunks::<2>().0 {
                                samples.push(i16::from_le_bytes(*chunk));
                            }
                            for ev in seg.push_frame(&samples) {
                                let _ = tx.send(ev);
                            }
                            if running_bg.load(Ordering::Acquire) {
                                hdr.dwBytesRecorded = 0;
                                hdr.dwFlags &= !WHDR_DONE_FLAG;
                                let _ = unsafe { waveInAddBuffer(guard.hwi, hdr, hdr_size) };
                            }
                        }
                    }
                }
                for ev in seg.flush() {
                    let _ = tx.send(ev);
                }
                // `buffers` must outlive `guard` (WaveInGuard drops before `buffers` is dropped).
                drop(guard);
                let _ = &buffers as *const _ as *const c_void;
            });

            match ready_rx.recv() {
                Ok(Ok(stop_event_raw)) => Ok(Self {
                    running,
                    stop_event_raw,
                    rx: Mutex::new(rx),
                    thread: Some(handle),
                }),
                Ok(Err(msg)) => {
                    running.store(false, Ordering::Release);
                    let _ = handle.join();
                    Err(NativeError::Win32(msg))
                }
                Err(_) => {
                    running.store(false, Ordering::Release);
                    let _ = handle.join();
                    Err(NativeError::Win32(
                        "Native voice thread terminated during startup".into(),
                    ))
                }
            }
        }

        pub fn is_running(&self) -> bool {
            self.running.load(Ordering::Acquire)
        }

        pub fn poll_event(&self) -> Option<VoiceEvent> {
            self.rx.lock().ok()?.try_recv().ok()
        }

        pub fn stop(&mut self) {
            self.running.store(false, Ordering::Release);
            if self.stop_event_raw != 0 {
                // SAFETY: Wake WaitForSingleObject cleanly if handle is still valid inside active thread.
                unsafe {
                    let _ = SetEvent(HANDLE(self.stop_event_raw as *mut c_void));
                }
                self.stop_event_raw = 0;
            }
            if let Some(handle) = self.thread.take() {
                let _ = handle.join();
            }
        }
    }

    impl Drop for NativeVoiceListener {
        fn drop(&mut self) {
            self.stop();
        }
    }
}

#[cfg(not(windows))]
mod cap {
    use super::*;

    pub struct NativeVoiceListener;

    impl NativeVoiceListener {
        pub fn start(_cfg: SegmenterConfig) -> Result<Self> {
            Err(NativeError::Win32(
                "Native microphone capture requires Windows".into(),
            ))
        }

        pub fn is_running(&self) -> bool {
            false
        }

        pub fn poll_event(&self) -> Option<VoiceEvent> {
            None
        }

        pub fn stop(&mut self) {}
    }
}

pub use cap::NativeVoiceListener;

#[cfg(test)]
mod tests {
    use super::*;

    fn speech_frame(len: usize, amp: f64) -> Vec<i16> {
        (0..len)
            .map(|i| {
                let phase = 2.0 * std::f64::consts::PI * 500.0 * (i as f64) / 16000.0;
                (phase.sin() * amp) as i16
            })
            .collect()
    }

    #[test]
    fn energy_vad_distinguishes_silence_and_speech_band_tone() {
        let silence = vec![0i16; 480];
        let s_res = analyze_pcm16_frame(&silence, VadConfig::default());
        assert!(!s_res.is_speech);

        let tone = speech_frame(480, 4000.0);
        let t_res = analyze_pcm16_frame(&tone, VadConfig::default());
        assert!(t_res.is_speech, "expected speech activity: {t_res:?}");
    }

    #[test]
    fn segmenter_handles_preroll_onset_and_hangover_wav_output() {
        let cfg = SegmenterConfig {
            onset_frames: 2,
            hangover_frames: 3,
            min_speech_frames: 3,
            preroll_frames: 2,
            ..Default::default()
        };
        let mut seg = VadUtteranceSegmenter::new(cfg);
        let silence = vec![0i16; 480];
        let tone = speech_frame(480, 5000.0);

        // Two silence pre-roll frames + one isolated spike + silence should not fire SpeechStart.
        assert!(seg.push_frame(&silence).is_empty());
        assert!(seg.push_frame(&tone).is_empty());
        assert!(seg.push_frame(&silence).is_empty());
        assert!(!seg.is_speaking());

        // Real onset (2 consecutive speech frames) emits SpeechStart immediately on 2nd frame.
        assert!(seg.push_frame(&tone).is_empty());
        let evs = seg.push_frame(&tone);
        assert!(matches!(evs.as_slice(), [VoiceEvent::SpeechStart { .. }]));
        assert!(seg.is_speaking());

        // More speech then 3 silent hangover frames emits valid RIFF WAV.
        assert!(seg.push_frame(&tone).is_empty());
        assert!(seg.push_frame(&silence).is_empty());
        assert!(seg.push_frame(&silence).is_empty());
        let done = seg.push_frame(&silence);
        assert_eq!(done.len(), 1);
        match &done[0] {
            VoiceEvent::UtteranceReady {
                wav_bytes,
                duration_ms,
                ..
            } => {
                assert_eq!(&wav_bytes[0..4], b"RIFF");
                assert_eq!(&wav_bytes[8..12], b"WAVE");
                assert!(*duration_ms >= 150);
            }
            other => panic!("unexpected event: {other:?}"),
        }
        assert!(!seg.is_speaking());
    }
}
