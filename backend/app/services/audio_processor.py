"""Audio validation, decoding, quality assessment, low-volume recovery, and noise reduction.

Microphone recordings are processed strictly in memory / short-lived temp files
and are NEVER permanently persisted by default.
"""

from __future__ import annotations

import io
import math
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
from scipy import signal

from app.config import Settings
from app.schemas import AudioQualityReport

TARGET_SAMPLE_RATE = 16000

ALLOWED_EXTENSIONS = {".wav", ".webm", ".ogg", ".mp3", ".m4a", ".flac"}
ALLOWED_CONTENT_TYPES = {
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/webm",
    "audio/ogg",
    "audio/mpeg",
    "audio/mp3",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/flac",
    "audio/x-flac",
    "application/octet-stream",
}


class AudioValidationError(Exception):
    """Raised when uploaded/recorded audio fails format, size, or decode validation."""

    def __init__(self, error_code: str, message: str, details: Optional[dict] = None):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.details = details or {}


@dataclass
class ProcessedAudio:
    waveform: np.ndarray  # mono float32 in [-1.0, 1.0] at TARGET_SAMPLE_RATE
    sample_rate: int
    quality: AudioQualityReport


def is_ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def is_soundfile_available() -> bool:
    try:
        import soundfile  # noqa: F401
        return True
    except ImportError:
        return False


def _detect_format_from_bytes(data: bytes, filename: Optional[str]) -> str:
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if len(data) >= 4 and data[:4] == b"RIFF" and (len(data) < 12 or data[8:12] != b"WAVE"):
        return "unknown"
    if data[:4] == b"fLaC":
        return "flac"
    if data[:4] == b"OggS":
        return "ogg"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    if data[:3] == b"ID3" or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        return "mp3"
    if len(data) >= 8 and data[4:8] == b"ftyp":
        return "m4a"
    if filename:
        ext = Path(filename).suffix.lower().lstrip(".")
        if ext == "wav":
            # A valid WAV must start with RIFF...WAVE magic bytes
            return "unknown"
        if f".{ext}" in ALLOWED_EXTENSIONS:
            return ext
    return "unknown"


def _decode_wav_stdlib(data: bytes) -> Tuple[np.ndarray, int, int]:
    """Decode standard PCM WAV using Python stdlib `wave` module."""
    with wave.open(io.BytesIO(data), "rb") as wf:
        channels = wf.getnchannels()
        sample_rate = wf.getframerate()
        sampwidth = wf.getsampwidth()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    if channels <= 0 or sample_rate <= 0 or nframes == 0:
        raise AudioValidationError("EMPTY_AUDIO", "The uploaded WAV file contains no audio frames.")

    if sampwidth == 1:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 2:
        arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sampwidth == 3:
        raw_bytes = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        signed = (
            raw_bytes[:, 0].astype(np.int32)
            | (raw_bytes[:, 1].astype(np.int32) << 8)
            | (raw_bytes[:, 2].astype(np.int32) << 16)
        )
        signed = np.where(signed & 0x800000, signed - 0x1000000, signed)
        arr = signed.astype(np.float32) / 8388608.0
    elif sampwidth == 4:
        arr = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise AudioValidationError(
            "UNSUPPORTED_WAV_DEPTH",
            f"Unsupported WAV bit depth ({sampwidth * 8}-bit).",
        )

    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)
    return np.clip(arr, -1.0, 1.0).astype(np.float32), int(sample_rate), int(channels)


def _decode_with_soundfile(data: bytes) -> Tuple[np.ndarray, int, int]:
    import soundfile as sf

    arr, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    channels = int(arr.shape[1]) if arr.ndim == 2 else 1
    mono = arr.mean(axis=1) if channels > 1 else arr[:, 0]
    return np.clip(mono, -1.0, 1.0).astype(np.float32), int(sr), channels


def _decode_with_ffmpeg(data: bytes, fmt: str) -> Tuple[np.ndarray, int, int]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise AudioValidationError(
            "DECODER_UNAVAILABLE",
            f"Cannot decode '{fmt}' audio because ffmpeg is not installed on this server. "
            "Upload a PCM WAV file, use in-browser recording (which captures 16 kHz PCM WAV directly), "
            "or install ffmpeg.",
        )

    suffix = f".{fmt}" if fmt != "unknown" else ".bin"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as src:
        src.write(data)
        src_path = Path(src.name)

    try:
        # Fixed argument list, shell=False — never passes user input to shell.
        cmd = [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            "-ac",
            "1",
            "-ar",
            str(TARGET_SAMPLE_RATE),
            "pipe:1",
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
        if proc.returncode != 0 or not proc.stdout:
            stderr_msg = proc.stderr.decode("utf-8", errors="ignore").strip()[:300]
            raise AudioValidationError(
                "AUDIO_DECODE_FAILED",
                f"Failed to decode '{fmt}' audio file. {stderr_msg or 'File may be corrupted.'}",
            )
        mono = np.frombuffer(proc.stdout, dtype="<f4").copy()
        return np.clip(mono, -1.0, 1.0), TARGET_SAMPLE_RATE, 1
    finally:
        src_path.unlink(missing_ok=True)


def _decode_audio_bytes(data: bytes, fmt: str) -> Tuple[np.ndarray, int, int]:
    if fmt == "wav":
        try:
            return _decode_wav_stdlib(data)
        except (wave.Error, EOFError, ValueError):
            if is_soundfile_available():
                return _decode_with_soundfile(data)
            return _decode_with_ffmpeg(data, fmt)

    if fmt in {"flac", "ogg"} and is_soundfile_available():
        try:
            return _decode_with_soundfile(data)
        except Exception:
            return _decode_with_ffmpeg(data, fmt)

    return _decode_with_ffmpeg(data, fmt)


def _resample_to_target(waveform: np.ndarray, orig_sr: int, target_sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    if orig_sr == target_sr or len(waveform) == 0:
        return waveform.astype(np.float32)
    gcd = math.gcd(int(orig_sr), int(target_sr))
    up = target_sr // gcd
    down = orig_sr // gcd
    resampled = signal.resample_poly(waveform, up, down).astype(np.float32)
    return np.clip(resampled, -1.0, 1.0)


def _frame_rms(waveform: np.ndarray, sr: int, frame_ms: float = 30.0) -> Tuple[np.ndarray, int]:
    frame_len = max(1, int(sr * frame_ms / 1000.0))
    n_frames = len(waveform) // frame_len
    if n_frames < 1:
        rms = float(np.sqrt(np.mean(waveform ** 2) + 1e-12))
        return np.array([rms], dtype=np.float32), frame_len
    frames = waveform[: n_frames * frame_len].reshape(n_frames, frame_len)
    return np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12), frame_len


def _trim_silence(waveform: np.ndarray, sr: int, silence_thresh: float) -> Tuple[np.ndarray, float]:
    """Trim leading/trailing dead air while keeping generous 300 ms padding for slow speech."""
    if len(waveform) < sr // 2:
        return waveform, 0.0
    f_rms, frame_len = _frame_rms(waveform, sr, 25.0)
    active_idx = np.where(f_rms >= silence_thresh)[0]
    if len(active_idx) == 0:
        return waveform, 0.0
    pad_samples = int(sr * 0.30)
    start = max(0, int(active_idx[0]) * frame_len - pad_samples)
    end = min(len(waveform), int(active_idx[-1] + 1) * frame_len + pad_samples)
    trimmed = waveform[start:end]
    trimmed_sec = max(0.0, (len(waveform) - len(trimmed)) / sr)
    return trimmed, round(trimmed_sec, 3)


def _normalize_low_volume(waveform: np.ndarray, speech_level: float, target_rms: float = 0.11) -> Tuple[np.ndarray, float]:
    """Lift soft/low-volume speech (up to +24 dB) using 99.5th-percentile peak + soft limiter
    so a single mic tap/pop spike never prevents quiet speech from being boosted clearly."""
    if speech_level <= 1e-5 or speech_level >= target_rms * 0.72:
        return waveform, 0.0
    # Use 99.5th percentile amplitude instead of absolute max so isolated transient clicks don't block gain
    p995_peak = float(np.percentile(np.abs(waveform), 99.5)) + 1e-6
    desired_gain = target_rms / speech_level
    max_safe_gain = 0.90 / p995_peak
    gain = min(desired_gain, max_safe_gain, 16.0)
    if gain <= 1.05:
        return waveform, 0.0
    gain_db = round(20.0 * math.log10(gain), 2)
    boosted = waveform * gain
    # Smooth soft-knee limiter above 0.85 so rare transient spikes don't hard-clip
    abs_b = np.abs(boosted)
    if float(np.max(abs_b)) > 0.95:
        boosted = np.tanh(boosted * 1.1) / np.tanh(1.1)
    return np.clip(boosted, -1.0, 1.0).astype(np.float32), gain_db


def _apply_noise_reduction(waveform: np.ndarray, sr: int, snr_db: Optional[float] = None) -> np.ndarray:
    """Apply speech-preserving preprocessing compatible with Whisper:
    1. DC offset removal
    2. 80 Hz 2nd-order Butterworth high-pass filter (removes AC hum / mic rumble / wind thumps)
    3. Conservative STFT spectral subtraction ONLY when noise is actually present (SNR < 14 dB)
       — running spectral subtraction on clean 20–33 dB recordings smears consonants like 'Swiggy'!

    NOTE: Does NOT promise perfect background-noise removal in heavy noise.
    """
    if len(waveform) < sr // 10:
        return waveform

    cleaned = waveform - float(np.mean(waveform))
    nyq = 0.5 * sr
    sos = signal.butter(2, min(80.0 / nyq, 0.99), btype="highpass", output="sos")
    cleaned = signal.sosfiltfilt(sos, cleaned).astype(np.float32)

    # Skip STFT spectral subtraction & gating on clean recordings so consonants stay razor-sharp
    if snr_db is not None and snr_db >= 14.0:
        return np.clip(cleaned, -1.0, 1.0).astype(np.float32)

    # Conservative spectral noise reduction using STFT
    n_fft = 512
    hop = 128
    if len(cleaned) >= n_fft * 4:
        freqs, times, zxx = signal.stft(cleaned, fs=sr, nperseg=n_fft, noverlap=n_fft - hop)
        mag = np.abs(zxx)
        phase = np.angle(zxx)
        # Estimate stationary background noise spectrum from quietest 15% energy frames
        frame_energies = np.mean(mag ** 2, axis=0)
        if len(frame_energies) >= 6:
            quiet_cutoff = np.percentile(frame_energies, 15)
            quiet_mask = frame_energies <= quiet_cutoff
            if np.any(quiet_mask):
                noise_mag = np.mean(mag[:, quiet_mask], axis=1, keepdims=True)
                # Conservative oversubtraction (0.65) with 0.30 spectral floor so slow/soft speech stays clear
                snr_ratio = mag / (noise_mag + 1e-6)
                mask = np.clip(1.0 - 0.65 / np.maximum(snr_ratio, 1e-6), 0.30, 1.0)
                # Light temporal smoothing on the gain mask
                if mask.shape[1] >= 3:
                    kernel = np.array([0.2, 0.6, 0.2], dtype=np.float32)
                    mask = np.apply_along_axis(lambda m: np.convolve(m, kernel, mode="same"), 1, mask)
                zxx_clean = (mag * mask) * np.exp(1j * phase)
                _, reconstructed = signal.istft(zxx_clean, fs=sr, nperseg=n_fft, noverlap=n_fft - hop)
                cleaned = reconstructed[: len(cleaned)].astype(np.float32)

    # Very gentle soft frame gate only when there is strong speech vs floor separation
    f_rms, frame_len = _frame_rms(cleaned, sr, 25.0)
    if len(f_rms) >= 8:
        noise_floor = float(np.percentile(f_rms, 10))
        speech_level = float(np.percentile(f_rms, 95))
        if noise_floor > 0 and speech_level > noise_floor * 3.5:
            gate_thresh = noise_floor * 1.35
            gains = np.where(f_rms < gate_thresh, 0.60, 1.0).astype(np.float32)
            gains = np.convolve(gains, np.array([0.25, 0.5, 0.25], dtype=np.float32), mode="same")
            n_frames = len(gains)
            frames = cleaned[: n_frames * frame_len].reshape(n_frames, frame_len)
            cleaned[: n_frames * frame_len] = (frames * gains[:, None]).reshape(-1)

    return np.clip(cleaned, -1.0, 1.0).astype(np.float32)


def validate_and_process_audio(
    data: bytes,
    filename: Optional[str],
    content_type: Optional[str],
    settings: Settings,
    apply_denoise: Optional[bool] = None,
) -> ProcessedAudio:
    """Validate uploaded audio bytes, decode to 16 kHz mono, assess quality, recover low volume, and denoise."""
    if not data:
        raise AudioValidationError("EMPTY_FILE", "Audio file is empty (0 bytes). Please record or select a valid file.")

    if len(data) > settings.max_audio_upload_bytes:
        raise AudioValidationError(
            "FILE_TOO_LARGE",
            f"Audio file exceeds the maximum allowed size of {settings.max_audio_upload_mb:.0f} MB.",
            {"file_size_bytes": len(data), "max_bytes": settings.max_audio_upload_bytes},
        )

    ext = Path(filename).suffix.lower() if filename else ""
    if ext and ext not in ALLOWED_EXTENSIONS:
        raise AudioValidationError(
            "UNSUPPORTED_FORMAT",
            f"Unsupported file extension '{ext}'. Allowed formats: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
        )

    normalized_ct = (content_type or "").split(";")[0].strip().lower()
    if normalized_ct and normalized_ct not in ALLOWED_CONTENT_TYPES and not normalized_ct.startswith("audio/"):
        raise AudioValidationError(
            "UNSUPPORTED_MIME_TYPE",
            f"Unsupported content type '{normalized_ct}'. Please upload an audio file.",
        )

    detected_fmt = _detect_format_from_bytes(data, filename)
    if detected_fmt == "unknown":
        raise AudioValidationError(
            "INVALID_AUDIO_FORMAT",
            "Could not recognize a valid audio format from the file header. "
            "Supported formats: WAV, WEBM, OGG, MP3, M4A, FLAC.",
        )

    waveform, orig_sr, channels = _decode_audio_bytes(data, detected_fmt)
    waveform = _resample_to_target(waveform, orig_sr, TARGET_SAMPLE_RATE)

    if len(waveform) == 0:
        raise AudioValidationError("EMPTY_AUDIO", "Decoded audio contains no samples.")

    duration = float(len(waveform) / TARGET_SAMPLE_RATE)
    # Remove DC offset before measuring RMS/silence so biased mics don't look active
    waveform_centered = waveform - float(np.mean(waveform))
    rms = float(np.sqrt(np.mean(waveform_centered ** 2) + 1e-12))
    peak = float(np.max(np.abs(waveform_centered)))
    clipping_ratio = float(np.mean(np.abs(waveform) >= 0.99))

    frame_rms, _ = _frame_rms(waveform_centered, TARGET_SAMPLE_RATE, 30.0)
    # Use 10th vs 95th percentile so slow speech with pauses isn't penalized as low-SNR noise
    noise_floor = float(np.percentile(frame_rms, 10))
    speech_p95 = float(np.percentile(frame_rms, 95))
    estimated_snr_db: Optional[float] = None
    if noise_floor > 1e-6 and speech_p95 > 1e-6:
        estimated_snr_db = round(20.0 * math.log10(max(speech_p95, 1e-6) / max(noise_floor, 1e-6)), 2)

    # Only reject truly dead/muted microphones; let slow, soft, or noisy speech reach Whisper
    hard_silence_rms = min(0.0008, settings.silence_rms_threshold * 0.12)
    is_hard_silent = rms < hard_silence_rms and peak < 0.006
    is_low_volume = (not is_hard_silent) and (rms < settings.silence_rms_threshold * 1.6 or peak < 0.08)
    has_speech_dynamics = estimated_snr_db is not None and estimated_snr_db >= 3.0

    # Effective silence threshold scales down for valid soft/slow speech
    effective_silence_thresh = min(settings.silence_rms_threshold, max(0.0012, speech_p95 * 0.15))
    silence_ratio = float(np.mean(frame_rms < effective_silence_thresh))

    issues: list[str] = []
    recommendations: list[str] = []
    is_acceptable = True
    is_likely_noise_only = False

    if duration < settings.min_audio_duration_sec:
        is_acceptable = False
        issues.append(f"Recording is too short ({duration:.2f}s < {settings.min_audio_duration_sec:.2f}s).")
        recommendations.append("Hold recording for the full sentence before pressing Stop.")

    if duration > settings.max_audio_duration_sec:
        is_acceptable = False
        issues.append(f"Recording exceeds maximum duration ({duration:.1f}s > {settings.max_audio_duration_sec:.0f}s).")
        recommendations.append("Split long instructions into shorter clips.")

    if is_hard_silent:
        is_acceptable = False
        issues.append(
            f"Recording is silent — no detectable audio (RMS={rms:.5f}, peak={peak:.4f}). "
            "The microphone may be muted, denied, or pointed at an inactive input device."
        )
        recommendations.append(
            "Select an active microphone from the Mic selector, check Windows Sound input level, or use text input."
        )
    elif is_low_volume and not has_speech_dynamics:
        # Only hard-reject dead flat hum; otherwise still boost and let Whisper attempt transcription
        if rms < 0.0025 and peak < 0.02 and (estimated_snr_db is None or estimated_snr_db < 1.5):
            is_acceptable = False
            is_likely_noise_only = True
            issues.append(
                f"Only very quiet flat background noise detected (RMS={rms:.4f}, est. SNR={estimated_snr_db or 0:.1f} dB)."
            )
            recommendations.append("Speak closer to the microphone, raise input gain, or use text input.")
        else:
            is_likely_noise_only = True
            issues.append(
                f"Soft/low-clarity audio detected (RMS={rms:.4f}, est. SNR={estimated_snr_db or 0:.1f} dB). "
                "Automatic volume boost applied and sent to speech recognition anyway."
            )
            recommendations.append("Review the transcription before confirming.")
    elif is_low_volume:
        issues.append(
            f"Soft or slow voice detected (RMS={rms:.4f}, peak={peak:.3f}). Automatic volume boost will be applied."
        )
        recommendations.append("You can review or edit the transcript if any word was missed.")

    if is_acceptable and not is_hard_silent and not is_likely_noise_only and estimated_snr_db is not None and estimated_snr_db < 3.0 and rms > 0.015:
        is_likely_noise_only = True
        issues.append(
            f"Continuous background noise with low speech variation detected (est. SNR={estimated_snr_db:.1f} dB). "
            "Attempting transcription anyway — results may be less accurate."
        )
        recommendations.append("Review the transcription before confirming.")
    elif is_acceptable and not is_likely_noise_only and estimated_snr_db is not None and estimated_snr_db < settings.min_snr_db_warn:
        issues.append(
            f"Background noise detected (est. SNR={estimated_snr_db:.1f} dB). Gentle noise reduction applied; attempting transcription."
        )
        recommendations.append("Review the transcription before confirming.")

    if is_acceptable and silence_ratio > 0.95:
        issues.append(f"Long pauses detected ({silence_ratio * 100:.0f}% quiet frames).")
        recommendations.append("Trim long pauses before speaking if words are missed.")

    if clipping_ratio > 0.02:
        issues.append(f"Audio clipping/distortion detected ({clipping_ratio * 100:.1f}% saturated samples).")
        recommendations.append("Lower microphone gain or speak slightly further from the microphone.")

    # Apply preprocessing pipeline when acceptable
    should_denoise = settings.enable_basic_denoise if apply_denoise is None else apply_denoise
    denoise_applied = False
    gain_applied_db = 0.0
    trimmed_seconds = 0.0
    final_waveform = waveform_centered

    if is_acceptable:
        if should_denoise:
            final_waveform = _apply_noise_reduction(final_waveform, TARGET_SAMPLE_RATE, snr_db=estimated_snr_db)
            denoise_applied = True
        # Measure active speech level (top 10% frames or p95) so short words in longer clips
        # don't over-boost background silence by +15 dB
        post_rms, _ = _frame_rms(final_waveform, TARGET_SAMPLE_RATE, 30.0)
        active_cut = max(0.004, float(np.percentile(post_rms, 80)))
        active_frames = post_rms[post_rms >= active_cut]
        post_speech = float(np.mean(active_frames)) if len(active_frames) > 0 else float(np.percentile(post_rms, 95))
        if silence_ratio > 0.55 and float(np.max(np.abs(final_waveform))) >= 0.25:
            # Avoid amplifying dead air when a short spoken word already has healthy peak level
            gain_applied_db = 0.0
        else:
            final_waveform, gain_applied_db = _normalize_low_volume(final_waveform, post_speech)
        # Trim empty leading/trailing dead air gently so slow first/last syllables stay intact
        final_waveform, trimmed_seconds = _trim_silence(final_waveform, TARGET_SAMPLE_RATE, max(0.0015, post_speech * 0.10))

    quality = AudioQualityReport(
        is_acceptable=is_acceptable,
        filename=Path(filename).name if filename else None,
        content_type=normalized_ct or None,
        file_size_bytes=len(data),
        original_format=detected_fmt,
        sample_rate_hz=orig_sr,
        channels=channels,
        duration_seconds=round(duration, 3),
        rms_energy=round(rms, 5),
        peak_amplitude=round(peak, 5),
        estimated_snr_db=estimated_snr_db,
        silence_ratio=round(silence_ratio, 3),
        clipping_ratio=round(clipping_ratio, 4),
        denoise_applied=denoise_applied,
        gain_applied_db=gain_applied_db,
        trimmed_seconds=trimmed_seconds,
        is_low_volume=is_low_volume,
        is_likely_noise_only=is_likely_noise_only,
        issues=issues,
        recommendations=recommendations,
    )
    return ProcessedAudio(waveform=final_waveform, sample_rate=TARGET_SAMPLE_RATE, quality=quality)


def save_temp_wav(waveform: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> Path:
    """Write a temporary 16-bit PCM WAV file for providers requiring a file path.

    Callers MUST delete the returned path in a `finally:` block.
    """
    pcm16 = np.clip(waveform * 32767.0, -32768, 32767).astype("<i2")
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp_path = Path(tmp.name)
    tmp.close()
    with wave.open(str(tmp_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return tmp_path
