"""
audio_pipeline.py
=================
Ekstraksi fitur audio untuk mendeteksi apakah suara adalah AI atau asli manusia.

Mendukung 3 mode engine ekstraksi:
  1. "praat"   -> Opsi ringan berbasis Praat (praat-parselmouth + NumPy).
                  Sangat cepat, hemat RAM/disk, ideal untuk PythonAnywhere Free Tier.
  2. "lite"    -> Opsi ultra-ringan murni NumPy + stdlib wave (tanpa library eksternal).
  3. "librosa" -> Mode penuh berbasis Librosa (untuk riset/training lokal).
  4. "auto"    -> Otomatis memilih engine terbaik yang tersedia (bisa diatur via env AUDIO_ENGINE).

Penggunaan:
  python audio_pipeline.py --file suara.wav --engine praat
  python audio_pipeline.py --real dataset/real_voice --ai dataset/ai_voice --engine praat
"""

import os
import sys
import io
import csv
import wave
import math
import shutil
import tempfile
import subprocess
import argparse
import warnings
import numpy as np

# Pastikan console Windows mendukung output UTF-8 (mencegah charmap error)
if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "buffer"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace", line_buffering=True)

warnings.filterwarnings("ignore")

# ─────────────────────────────────────────────
# DETEKSI ENGINE TERSEDIA
# ─────────────────────────────────────────────

def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def resolve_engine(engine: str = "auto") -> str:
    """
    Menentukan engine ekstraksi audio yang aktif.
    Urutan prioritas 'auto': praat -> librosa -> lite.
    Dapat dioverride lewat environment variable AUDIO_ENGINE.
    """
    requested = (engine or "auto").strip().lower()
    if requested == "auto":
        requested = os.environ.get("AUDIO_ENGINE", "auto").strip().lower()

    if requested == "auto":
        if _has_module("parselmouth"):
            return "praat"
        if _has_module("librosa"):
            return "librosa"
        return "lite"

    if requested == "praat" and not _has_module("parselmouth"):
        print("[WARN] praat-parselmouth tidak ditemukan, beralih ke mode 'lite'.", flush=True)
        return "lite"

    if requested == "librosa" and not _has_module("librosa"):
        if _has_module("parselmouth"):
            print("[WARN] librosa tidak ditemukan, beralih ke mode 'praat'.", flush=True)
            return "praat"
        print("[WARN] librosa tidak ditemukan, beralih ke mode 'lite'.", flush=True)
        return "lite"

    return requested if requested in ("praat", "lite", "librosa") else "lite"


# ─────────────────────────────────────────────
# HELPER: PEMBACA AUDIO CEPAT & HEMAT MEMORI
# ─────────────────────────────────────────────

def _read_wav_partial(file_path: str, max_duration: float = 30.0):
    """
    Baca file WAV PCM secara parsial (hanya max_duration detik pertama)
    menggunakan modul bawaan `wave`. Sangat cepat & hemat RAM untuk file WAV besar.
    """
    with wave.open(file_path, "rb") as w:
        orig_sr = w.getframerate()
        n_channels = w.getnchannels()
        sampwidth = w.getsampwidth()
        n_frames = w.getnframes()
        max_frames = min(n_frames, int(orig_sr * max_duration))
        raw = w.readframes(max_frames)

    if not raw:
        return np.array([], dtype=np.float64), orig_sr

    if sampwidth == 1:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    elif sampwidth == 2:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    elif sampwidth == 3:
        raw_u8 = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        signed = (
            raw_u8[:, 0].astype(np.int32)
            | (raw_u8[:, 1].astype(np.int32) << 8)
            | (raw_u8[:, 2].astype(np.int8).astype(np.int32) << 16)
        )
        arr = signed.astype(np.float64) / 8388608.0
    elif sampwidth == 4:
        arr = np.frombuffer(raw, dtype=np.int32).astype(np.float64) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth}")

    if n_channels > 1:
        arr = arr.reshape(-1, n_channels).mean(axis=1)

    return arr, int(orig_sr)


def _resample_linear(y: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    """Resampling cepat murni NumPy tanpa membutuhkan scipy/librosa."""
    if orig_sr == target_sr or len(y) == 0:
        return y
    target_len = max(1, int(round(len(y) * float(target_sr) / float(orig_sr))))
    x_old = np.arange(len(y), dtype=np.float64)
    x_new = np.linspace(0.0, len(y) - 1, target_len, dtype=np.float64)
    return np.interp(x_new, x_old, y)


def _load_audio_lightweight(file_path: str, duration: float = 30.0):
    """
    Memuat audio mono maksimal `duration` detik tanpa membebani RAM.
    Mendukung WAV (via wave stdlib), MP3/FLAC/AIFF (via parselmouth/soundfile/ffmpeg).
    Returns: (y_float64, orig_sr, parselmouth_sound_or_None)
    """
    ext = os.path.splitext(file_path)[-1].lower()

    # 1. Jalur tercepat: WAV PCM langsung dibaca sebagian dengan stdlib `wave`
    if ext == ".wav":
        try:
            y, orig_sr = _read_wav_partial(file_path, max_duration=duration)
            if len(y) > 0:
                return y, orig_sr, None
        except Exception:
            pass

    # 2. Jalur Parselmouth (Praat native reader: WAV, MP3, FLAC, AIFF, dll.)
    if _has_module("parselmouth"):
        try:
            import parselmouth
            snd = parselmouth.Sound(file_path)
            if snd.duration > duration:
                snd = snd.extract_part(0.0, float(duration))
            if snd.n_channels > 1:
                snd = snd.convert_to_mono()
            y = np.asarray(snd.values[0], dtype=np.float64)
            return y, int(snd.sampling_frequency), snd
        except Exception:
            pass

    # 3. Jalur SoundFile opsional (OGG, FLAC, WAV float32)
    if _has_module("soundfile"):
        try:
            import soundfile as sf
            with sf.SoundFile(file_path) as f:
                orig_sr = f.samplerate
                max_frames = int(orig_sr * duration)
                y = f.read(frames=max_frames, dtype="float64", always_2d=False)
            if y.ndim > 1:
                y = y.mean(axis=1)
            return np.asarray(y, dtype=np.float64), int(orig_sr), None
        except Exception:
            pass

    # 4. Jalur Konversi FFmpeg (untuk .m4a / .webm / .ogg jika ffmpeg tersedia)
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        tmp_wav = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tmp:
                tmp_wav = tmp.name
            cmd = [
                ffmpeg_bin, "-y", "-i", file_path,
                "-t", str(duration), "-ac", "1", "-ar", "22050",
                "-sample_fmt", "s16", tmp_wav,
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            y, orig_sr = _read_wav_partial(tmp_wav, max_duration=duration)
            return y, orig_sr, None
        except Exception:
            pass
        finally:
            if tmp_wav and os.path.exists(tmp_wav):
                try:
                    os.unlink(tmp_wav)
                except Exception:
                    pass

    # 5. Fallback terakhir: librosa jika tersedia
    if _has_module("librosa"):
        import librosa
        y, orig_sr = librosa.load(file_path, sr=22050, duration=duration, mono=True)
        return np.asarray(y, dtype=np.float64), int(orig_sr), None

    raise RuntimeError(f"Tidak ada decoder yang dapat membuka format {ext}.")


# ─────────────────────────────────────────────
# HELPER: KOMPUTASI MURNI NUMPY (SLANEY MFCC & STAT)
# ─────────────────────────────────────────────

def _compute_slaney_mfcc(y: np.ndarray, sr: int = 22050, n_mfcc: int = 13) -> np.ndarray:
    """
    Menghitung MFCC standar (Slaney Mel filterbank + Type-II Ortho DCT) murni dengan NumPy.
    Kompatibel langsung dengan skala MFCC librosa tanpa membutuhkan librosa/numba/scipy.
    Returns shape: (n_mfcc, n_frames)
    """
    n_fft = 2048
    hop = 512
    n_mels = 128

    if len(y) < n_fft:
        y = np.pad(y, (0, n_fft - len(y)), mode="constant")

    pad = np.pad(y, n_fft // 2, mode="reflect")
    n_frames = 1 + (len(pad) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + np.arange(n_frames)[:, None] * hop
    window = np.hanning(n_fft + 1)[:-1]
    frames = pad[idx] * window
    power_spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2

    def _hz_to_mel(freq):
        f_sp = 200.0 / 3.0
        min_log_hz = 1000.0
        min_log_mel = min_log_hz / f_sp
        logstep = math.log(6.4) / 27.0
        return np.where(
            freq >= min_log_hz,
            min_log_mel + np.log(np.maximum(freq, 1e-9) / min_log_hz) / logstep,
            freq / f_sp,
        )

    def _mel_to_hz(mel):
        f_sp = 200.0 / 3.0
        min_log_hz = 1000.0
        min_log_mel = min_log_hz / f_sp
        logstep = math.log(6.4) / 27.0
        return np.where(
            mel >= min_log_mel,
            min_log_hz * np.exp(logstep * (mel - min_log_mel)),
            mel * f_sp,
        )

    mels = np.linspace(_hz_to_mel(0.0), _hz_to_mel(sr / 2.0), n_mels + 2)
    freqs = _mel_to_hz(mels)
    fftfreqs = np.fft.rfftfreq(n_fft, 1.0 / sr)

    fb = np.zeros((n_mels, len(fftfreqs)), dtype=np.float64)
    for i in range(n_mels):
        lower = (fftfreqs - freqs[i]) / (freqs[i + 1] - freqs[i] + 1e-12)
        upper = (freqs[i + 2] - fftfreqs) / (freqs[i + 2] - freqs[i + 1] + 1e-12)
        enorm = 2.0 / (freqs[i + 2] - freqs[i] + 1e-12)
        fb[i] = np.maximum(0.0, np.minimum(lower, upper)) * enorm

    mel_spec = power_spec @ fb.T
    log_mel = 10.0 * np.log10(np.maximum(1e-10, mel_spec))
    log_mel = np.maximum(log_mel, log_mel.max() - 80.0)

    k = np.arange(n_mfcc)[:, None]
    n = np.arange(n_mels)[None, :]
    dct_mat = np.cos(math.pi * k * (2 * n + 1) / (2.0 * n_mels)) * math.sqrt(2.0 / n_mels)
    dct_mat[0] *= math.sqrt(0.5)

    mfcc = (log_mel @ dct_mat.T).T  # shape: (n_mfcc, n_frames)
    return mfcc


def _basic_signal_stats(y: np.ndarray):
    """Hitung ZCR dan RMS murni NumPy."""
    if len(y) < 2:
        return 0.0, 0.0
    frame_len = min(2048, len(y))
    hop = 512
    n_frames = max(1, 1 + (len(y) - frame_len) // hop)
    zcr_vals = []
    rms_vals = []
    for i in range(n_frames):
        seg = y[i * hop : i * hop + frame_len]
        if len(seg) < 2:
            continue
        signs = np.signbit(seg)
        zcr_vals.append(float(np.mean(signs[:-1] != signs[1:])))
        rms_vals.append(float(np.sqrt(np.mean(seg ** 2))))
    return (
        float(np.mean(zcr_vals)) if zcr_vals else 0.0,
        float(np.mean(rms_vals)) if rms_vals else 0.0,
    )


# ─────────────────────────────────────────────
# ENGINE 1: PRAAT (PRAAT-PARSELMOUTH — OPSI RINGAN)
# ─────────────────────────────────────────────

def _extract_with_praat(
    file_path: str,
    sr: int = 22050,
    duration: float = 30.0,
    native_praat: bool = False,
) -> dict:
    """
    Ekstraksi fitur ringan berbasis mesin C++ Praat (praat-parselmouth).
    Jika native_praat=False (default saat memakai detector_rules.json standar),
    MFCC & skala HNR diselaraskan agar akurat terhadap rule yang terkalibrasi.
    Jika native_praat=True (untuk kalibrasi detector_rules_praat.json),
    seluruh fitur menggunakan output asli Praat (To MFCC, To Harmonicity dB).
    """
    import parselmouth

    y_orig, orig_sr, snd = _load_audio_lightweight(file_path, duration=duration)
    if len(y_orig) == 0:
        return None

    if snd is None:
        snd = parselmouth.Sound(y_orig, sampling_frequency=float(orig_sr))

    features = {"file": os.path.basename(file_path), "engine": "praat"}

    # 1. Pitch (F0) menggunakan Praat autocorrelation
    try:
        pitch = snd.to_pitch(time_step=0.01, pitch_floor=65.41, pitch_ceiling=500.0)
        f0_all = pitch.selected_array["frequency"]
        voiced_mask = f0_all > 0
        f0_voiced = f0_all[voiced_mask]
    except Exception:
        pitch = None
        f0_voiced = np.array([], dtype=np.float64)
        voiced_mask = np.array([False])

    features["pitch_mean"]   = float(np.mean(f0_voiced)) if len(f0_voiced) > 0 else 0.0
    features["pitch_std"]    = float(np.std(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_min"]    = float(np.min(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_max"]    = float(np.max(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_range"]  = features["pitch_max"] - features["pitch_min"]
    features["voiced_ratio"] = float(np.mean(voiced_mask)) if len(voiced_mask) > 0 else 0.0

    # 2. Jitter & Shimmer menggunakan Praat PointProcess (standar lab fonetik)
    jitter_val = 0.0
    shimmer_val = 0.0
    if pitch is not None and len(f0_voiced) > 2:
        try:
            pp = parselmouth.praat.call([snd, pitch], "To PointProcess (cc)")
            j = float(parselmouth.praat.call(pp, "Get jitter (local)", 0, 0, 0.0001, 0.02, 1.3))
            s = float(parselmouth.praat.call([snd, pp], "Get shimmer (local)", 0, 0, 0.0001, 0.02, 1.3, 1.6))
            if not math.isnan(j):
                jitter_val = j
            if not math.isnan(s):
                shimmer_val = s
        except Exception:
            pass
    features["jitter"] = jitter_val
    features["shimmer"] = shimmer_val

    # 3. HNR menggunakan Praat Harmonicity (cc)
    hnr_db = 0.0
    try:
        harm = snd.to_harmonicity_cc(
            time_step=0.01, minimum_pitch=65.41, silence_threshold=0.1, periods_per_window=1.0
        )
        h = float(parselmouth.praat.call(harm, "Get mean", 0, 0))
        if not math.isnan(h):
            hnr_db = max(0.0, h)
    except Exception:
        hnr_db = 0.0

    features["hnr_praat_db"] = hnr_db
    # Jika memakai rules Praat native, gunakan dB langsung; jika rules standar, konversi proporsional
    features["hnr"] = hnr_db if native_praat else float(hnr_db / 5.5)

    # 4. MFCC (13 koefisien)
    if native_praat:
        mfcc_praat = snd.to_mfcc(number_of_coefficients=13).to_array()
        # Indeks 1..13 pada Praat to_array (indeks 0 adalah energi c0)
        for i in range(13):
            coef = mfcc_praat[i + 1] if (i + 1) < mfcc_praat.shape[0] else mfcc_praat[-1]
            features[f"mfcc_{i+1}_mean"] = float(np.mean(coef))
            features[f"mfcc_{i+1}_std"]  = float(np.std(coef))
    else:
        y_22k = _resample_linear(y_orig, orig_sr, sr)
        mfcc_np = _compute_slaney_mfcc(y_22k, sr=sr, n_mfcc=13)
        for i in range(13):
            features[f"mfcc_{i+1}_mean"] = float(np.mean(mfcc_np[i]))
            features[f"mfcc_{i+1}_std"]  = float(np.std(mfcc_np[i]))

    # 5. Statistik sinyal dasar & durasi
    zcr_mean, rms_mean = _basic_signal_stats(y_orig)
    features["zcr_mean"] = zcr_mean
    features["rms_mean"] = rms_mean
    features["duration_sec"] = float(snd.duration)

    return features


# ─────────────────────────────────────────────
# ENGINE 2: LITE (MURNI NUMPY — ZERO AUDIO LIB)
# ─────────────────────────────────────────────

def _extract_with_lite(file_path: str, sr: int = 22050, duration: float = 30.0) -> dict:
    """
    Fallback ultra-ringan murni NumPy + stdlib wave (jika Praat & Librosa tidak terpasang).
    """
    y_orig, orig_sr, _ = _load_audio_lightweight(file_path, duration=duration)
    if len(y_orig) == 0:
        return None

    y = _resample_linear(y_orig, orig_sr, sr)
    features = {"file": os.path.basename(file_path), "engine": "lite"}

    # 1. MFCC
    mfcc = _compute_slaney_mfcc(y, sr=sr, n_mfcc=13)
    for i in range(13):
        features[f"mfcc_{i+1}_mean"] = float(np.mean(mfcc[i]))
        features[f"mfcc_{i+1}_std"]  = float(np.std(mfcc[i]))

    # 2. Pitch (F0) lewat autokorelasi per frame
    frame_len = 2048
    hop = 512
    min_lag = max(1, int(sr / 500.0))
    max_lag = min(frame_len - 1, int(sr / 65.41))
    n_frames = max(1, 1 + (len(y) - frame_len) // hop)
    f0_list = []
    voiced_flags = []
    hnr_ratios = []

    for i in range(n_frames):
        seg = y[i * hop : i * hop + frame_len]
        if len(seg) < frame_len:
            continue
        energy = float(np.sum(seg ** 2))
        if energy < 1e-6:
            voiced_flags.append(False)
            continue
        seg_c = seg - np.mean(seg)
        acf = np.fft.irfft(np.abs(np.fft.rfft(seg_c, n=2 * frame_len)) ** 2)[:frame_len]
        if acf[0] <= 1e-12:
            voiced_flags.append(False)
            continue
        acf_norm = acf / acf[0]
        sub = acf_norm[min_lag:max_lag]
        if len(sub) == 0:
            voiced_flags.append(False)
            continue
        peak_idx = int(np.argmax(sub))
        peak_val = float(sub[peak_idx])
        if peak_val > 0.35:
            lag = min_lag + peak_idx
            f0_list.append(float(sr) / lag)
            voiced_flags.append(True)
            hnr_db_frame = 10.0 * math.log10(max(1e-4, peak_val / max(1e-4, 1.0 - peak_val)))
            hnr_ratios.append(max(0.0, hnr_db_frame / 5.5))
        else:
            voiced_flags.append(False)

    f0_voiced = np.array(f0_list, dtype=np.float64)
    features["pitch_mean"]   = float(np.mean(f0_voiced)) if len(f0_voiced) > 0 else 0.0
    features["pitch_std"]    = float(np.std(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_min"]    = float(np.min(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_max"]    = float(np.max(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_range"]  = features["pitch_max"] - features["pitch_min"]
    features["voiced_ratio"] = float(np.mean(voiced_flags)) if voiced_flags else 0.0

    # 3. Jitter & Shimmer
    features["jitter"] = (
        float(np.mean(np.abs(np.diff(f0_voiced))) / (np.mean(f0_voiced) + 1e-8))
        if len(f0_voiced) > 2 else 0.0
    )

    sh_hop = 256
    sh_len = 1024
    if len(y) >= sh_len:
        n_sh = 1 + (len(y) - sh_len) // sh_hop
        amp = np.array([np.max(np.abs(y[i * sh_hop : i * sh_hop + sh_len])) for i in range(n_sh)])
        features["shimmer"] = (
            float(np.mean(np.abs(np.diff(amp))) / (np.mean(amp) + 1e-8))
            if len(amp) > 2 else 0.0
        )
    else:
        features["shimmer"] = 0.0

    # 4. HNR aproksimasi kompatibel
    features["hnr"] = float(np.mean(hnr_ratios)) if hnr_ratios else 0.0

    # 5. ZCR, RMS, durasi
    zcr_mean, rms_mean = _basic_signal_stats(y)
    features["zcr_mean"] = zcr_mean
    features["rms_mean"] = rms_mean
    features["duration_sec"] = float(len(y) / sr)

    return features


# ─────────────────────────────────────────────
# ENGINE 3: LIBROSA (MODE PENUH LOKAL)
# ─────────────────────────────────────────────

def _extract_with_librosa(file_path: str, sr: int = 22050, duration: float = 30.0) -> dict:
    """Ekstraksi fitur lengkap berbasis Librosa (opsional untuk training/riset lokal)."""
    import librosa

    try:
        y, sr = librosa.load(file_path, sr=sr, duration=duration, mono=True)
    except Exception as e:
        print(f"[ERROR] Gagal memuat audio {file_path}: {e}")
        return None

    if len(y) == 0:
        print(f"[WARN] Audio kosong: {file_path}")
        return None

    features = {"file": os.path.basename(file_path), "engine": "librosa"}

    # 1. MFCC
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13)
    for i, coef in enumerate(mfcc):
        features[f"mfcc_{i+1}_mean"] = float(np.mean(coef))
        features[f"mfcc_{i+1}_std"]  = float(np.std(coef))

    # 2. Delta MFCC
    delta_mfcc = librosa.feature.delta(mfcc)
    for i, coef in enumerate(delta_mfcc):
        features[f"delta_mfcc_{i+1}_mean"] = float(np.mean(coef))

    # 3. Pitch (F0)
    try:
        f0, voiced_flag, voiced_prob = librosa.pyin(
            y, fmin=librosa.note_to_hz("C2"), fmax=librosa.note_to_hz("C7"),
            sr=sr, frame_length=2048
        )
        f0_voiced = f0[~np.isnan(f0)] if f0 is not None else np.array([0.0])
    except Exception:
        f0_voiced = np.array([0.0])
        voiced_flag = np.array([False])

    features["pitch_mean"]   = float(np.mean(f0_voiced)) if len(f0_voiced) > 0 else 0.0
    features["pitch_std"]    = float(np.std(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_min"]    = float(np.min(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_max"]    = float(np.max(f0_voiced))  if len(f0_voiced) > 0 else 0.0
    features["pitch_range"]  = features["pitch_max"] - features["pitch_min"]
    features["voiced_ratio"] = float(np.mean(voiced_flag)) if voiced_flag is not None and len(voiced_flag) > 0 else 0.0

    # 4. Spectral Features
    spec_centroid  = librosa.feature.spectral_centroid(y=y, sr=sr)
    spec_bandwidth = librosa.feature.spectral_bandwidth(y=y, sr=sr)
    spec_rolloff   = librosa.feature.spectral_rolloff(y=y, sr=sr, roll_percent=0.85)
    spec_flatness  = librosa.feature.spectral_flatness(y=y)
    spec_contrast  = librosa.feature.spectral_contrast(y=y, sr=sr, n_bands=6)

    features["spec_centroid_mean"]  = float(np.mean(spec_centroid))
    features["spec_centroid_std"]   = float(np.std(spec_centroid))
    features["spec_bandwidth_mean"] = float(np.mean(spec_bandwidth))
    features["spec_bandwidth_std"]  = float(np.std(spec_bandwidth))
    features["spec_rolloff_mean"]   = float(np.mean(spec_rolloff))
    features["spec_flatness_mean"]  = float(np.mean(spec_flatness))
    for i in range(spec_contrast.shape[0]):
        features[f"spec_contrast_{i}_mean"] = float(np.mean(spec_contrast[i]))

    # 5. Chroma
    chroma = librosa.feature.chroma_stft(y=y, sr=sr)
    features["chroma_mean"] = float(np.mean(chroma))
    features["chroma_std"]  = float(np.std(chroma))

    # 6. Zero Crossing Rate & RMS
    zcr = librosa.feature.zero_crossing_rate(y)
    features["zcr_mean"] = float(np.mean(zcr))
    features["zcr_std"]  = float(np.std(zcr))

    rms = librosa.feature.rms(y=y)
    features["rms_mean"] = float(np.mean(rms))
    features["rms_std"]  = float(np.std(rms))

    # 7. Harmonic / Percussive
    y_harmonic, y_percussive = librosa.effects.hpss(y)
    features["harmonic_mean"]   = float(np.mean(np.abs(y_harmonic)))
    features["percussive_mean"] = float(np.mean(np.abs(y_percussive)))
    features["hnr"] = float(np.mean(np.abs(y_harmonic)) / (np.mean(np.abs(y_percussive)) + 1e-8))

    # 8. Tempo
    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    features["tempo"] = float(np.asarray(tempo).item() if np.ndim(tempo) > 0 else tempo)

    # 9. Jitter & Shimmer
    if len(f0_voiced) > 2:
        features["jitter"] = float(np.mean(np.abs(np.diff(f0_voiced))) / (np.mean(f0_voiced) + 1e-8))
    else:
        features["jitter"] = 0.0

    frames = librosa.util.frame(y, frame_length=1024, hop_length=256)
    amp_per_frame = np.max(np.abs(frames), axis=0)
    if len(amp_per_frame) > 2:
        features["shimmer"] = float(np.mean(np.abs(np.diff(amp_per_frame))) / (np.mean(amp_per_frame) + 1e-8))
    else:
        features["shimmer"] = 0.0

    features["duration_sec"] = float(librosa.get_duration(y=y, sr=sr))
    return features


# ─────────────────────────────────────────────
# FUNGSI UTAMA: EKSTRAKSI FITUR
# ─────────────────────────────────────────────

def extract_features(
    file_path: str,
    sr: int = 22050,
    duration: float = 30.0,
    engine: str = "auto",
    native_praat: bool = False,
) -> dict:
    """
    Ekstrak fitur audio dari satu file (.wav / .mp3 / .ogg / .flac / .m4a / .webm).

    Parameters
    ----------
    file_path    : str   -> path ke file audio
    sr           : int   -> sample rate target (default 22050 Hz)
    duration     : float -> potong audio maksimal (detik), default 30 detik
    engine       : str   -> "auto" | "praat" | "lite" | "librosa"
    native_praat : bool  -> jika True, gunakan skala Praat murni untuk MFCC & HNR
    """
    chosen = resolve_engine(engine)
    try:
        if chosen == "praat":
            return _extract_with_praat(file_path, sr=sr, duration=duration, native_praat=native_praat)
        if chosen == "librosa":
            return _extract_with_librosa(file_path, sr=sr, duration=duration)
        return _extract_with_lite(file_path, sr=sr, duration=duration)
    except Exception as e:
        print(f"[ERROR] Gagal mengekstrak fitur ({chosen}) dari {file_path}: {e}", flush=True)
        # Fallback darurat ke lite jika praat/librosa gagal
        if chosen != "lite":
            try:
                return _extract_with_lite(file_path, sr=sr, duration=duration)
            except Exception:
                pass
        return None


# ─────────────────────────────────────────────
# BATCH: PROSES SELURUH FOLDER
# ─────────────────────────────────────────────

def process_folder(
    folder_path: str,
    label: str,
    max_files: int = None,
    duration: float = 30.0,
    engine: str = "auto",
    native_praat: bool = False,
) -> list:
    """
    Proses semua file audio di folder, tambahkan label ('human' atau 'ai').
    """
    if not os.path.exists(folder_path):
        os.makedirs(folder_path, exist_ok=True)
        return []

    supported = (".wav", ".mp3", ".ogg", ".flac", ".m4a", ".webm")
    files = [
        f for f in os.listdir(folder_path)
        if f.lower().endswith(supported)
    ]
    if max_files:
        files = files[:max_files]

    results = []
    for i, fname in enumerate(files, 1):
        fpath = os.path.join(folder_path, fname)
        print(f"  [{i}/{len(files)}] Memproses: {fname} ...", flush=True)
        feats = extract_features(fpath, duration=duration, engine=engine, native_praat=native_praat)
        if feats:
            feats["label"] = label
            results.append(feats)
    return results


def build_features_csv(
    real_folder: str,
    ai_folder: str,
    output_csv: str = "features.csv",
    duration: float = 30.0,
    engine: str = "auto",
    native_praat: bool = False,
):
    """
    Buat features.csv dari dua folder: real_voice & ai_voice.
    Menggunakan library bawaan csv (tanpa ketergantungan pandas).
    """
    chosen = resolve_engine(engine)
    print(f"\n⚙️  Engine ekstraksi aktif: {chosen.upper()}", flush=True)
    print(f"\n📂 Memproses suara MANUSIA dari: {real_folder} (durasi: {duration}s/file)", flush=True)
    human_data = process_folder(real_folder, label="human", duration=duration, engine=chosen, native_praat=native_praat)
    print(f"   ✓ Selesai: {len(human_data)} file suara manusia.", flush=True)

    print(f"\n📂 Memproses suara AI dari: {ai_folder} (durasi: {duration}s/file)", flush=True)
    ai_data = process_folder(ai_folder, label="ai", duration=duration, engine=chosen, native_praat=native_praat)
    print(f"   ✓ Selesai: {len(ai_data)} file suara AI.", flush=True)

    all_data = human_data + ai_data
    if not all_data:
        print("\n[!] Belum ada file audio yang ditemukan di folder dataset.")
        print(f"    1. Masukkan file audio suara asli (.wav/.mp3) ke: {real_folder}")
        print(f"    2. Masukkan file audio suara AI (.wav/.mp3) ke: {ai_folder}")
        print("    Lalu jalankan kembali: python audio_pipeline.py\n", flush=True)
        return None

    sample = all_data[0]
    fieldnames = ["file"] + [k for k in sample.keys() if k not in ("file", "label")] + ["label"]

    with open(output_csv, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_data)

    print(f"\n✅ Fitur tersimpan di: {output_csv}", flush=True)
    print(f"   Total sampel: {len(all_data)} ({len(human_data)} human, {len(ai_data)} AI)\n", flush=True)
    return all_data


# ─────────────────────────────────────────────
# MAIN CLI
# ─────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ekstraksi fitur audio AI Detector (GuardiVoice)")
    parser.add_argument("--file",         type=str, help="Ekstrak fitur satu file")
    parser.add_argument("--real",         type=str, default="dataset/real_voice", help="Folder suara manusia")
    parser.add_argument("--ai",           type=str, default="dataset/ai_voice",   help="Folder suara AI")
    parser.add_argument("--output",       type=str, default="features.csv",       help="Output CSV")
    parser.add_argument("--duration",     type=float, default=30.0,               help="Durasi audio yang dianalisis per file (detik)")
    parser.add_argument("--engine",       type=str, default="auto",               choices=["auto", "praat", "lite", "librosa"], help="Pilih engine ekstraksi")
    parser.add_argument("--native-praat", action="store_true",                    help="Gunakan skala asli Praat untuk MFCC & HNR")
    args = parser.parse_args()

    if args.file:
        chosen = resolve_engine(args.engine)
        feats = extract_features(args.file, duration=args.duration, engine=chosen, native_praat=args.native_praat)
        if feats:
            print(f"\nFitur audio ({chosen}) yang berhasil diekstrak:")
            for k, v in feats.items():
                print(f"  {k:35s}: {v}")

            # Evaluasi langsung dengan Algoritma BAMBS jika konfigurasi tersedia
            try:
                from bambs_algorithm import BAMBSDetector
                base_dir = os.path.dirname(os.path.abspath(__file__))
                rules_file = "detector_rules_praat.json" if (chosen == "praat" and args.native_praat) else "detector_rules.json"
                rules_path = os.path.join(base_dir, "models", rules_file)
                if not os.path.exists(rules_path):
                    rules_path = os.path.join(base_dir, "models", "detector_rules.json")
                if os.path.exists(rules_path):
                    det = BAMBSDetector.load_json(rules_path)
                    res = det.predict(feats)
                    print(f"\n[BAMBS Result] {res['verdict']} ({res['confidence']}%)")
                    print(f"  Ringkasan: {res['summary_text']}")
            except Exception as e:
                print(f"\n[WARN] Evaluasi BAMBS dilewati: {e}")
    else:
        build_features_csv(
            args.real, args.ai,
            output_csv=args.output,
            duration=args.duration,
            engine=args.engine,
            native_praat=args.native_praat,
        )
