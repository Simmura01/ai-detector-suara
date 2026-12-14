"""
main.py — FastAPI Backend (BAMBS Lightweight Version)
=====================================================
API server ringan untuk deteksi suara AI vs Manusia menggunakan Algoritma BAMBS
(Bio-Acoustic Multi-Boundary Scoring) berbasis 4 batasan fisik akustik utama.

Mendukung opsi ekstraksi ringan berbasis Praat (`praat-parselmouth`) sehingga dapat
berjalan lancar di PythonAnywhere Free Tier tanpa memerlukan librosa/numba/llvmlite.

Jalankan:
  uvicorn main:app --reload --host 0.0.0.0 --port 8000

Endpoint:
  GET  /            → health check
  GET  /health      → health check
  GET  /info        → info algoritma, engine aktif & 4 batasan
  POST /predict     → upload file audio, dapat prediksi + diagnosa batasan
  POST /predict-url → kirim URL audio (opsional)
"""

import os
import tempfile
import warnings
import traceback

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

warnings.filterwarnings("ignore")

# ── Import pipeline fitur ringan & algoritma kustom ───────────────────────
from audio_pipeline import extract_features, resolve_engine
from bambs_algorithm import BAMBSDetector, KEY_BOUNDARIES

# ── Inisialisasi FastAPI ──────────────────────────────────────────────────
app = FastAPI(
    title="AI Detector Suara API (BAMBS)",
    description="Deteksi suara AI vs Manusia berbasis 4 Batasan Fisik Akustik Transparan.",
    version="2.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(BASE_DIR, "models", "detector_rules.json")
PRAAT_RULES_PATH = os.path.join(BASE_DIR, "models", "detector_rules_praat.json")
MODEL_PATH = os.path.join(BASE_DIR, "models", "detector.pkl")

MAX_AUDIO_SECONDS = float(os.environ.get("MAX_AUDIO_SECONDS", "20.0"))

detector_instance = None
model_meta = None
active_engine = resolve_engine("auto")
using_native_praat_rules = False


@app.on_event("startup")
def load_model():
    global detector_instance, model_meta, active_engine, using_native_praat_rules

    active_engine = resolve_engine("auto")
    using_native_praat_rules = False

    # Prioritas 1: Jika pakai Praat dan sudah ada kalibrasi khusus Praat native
    if active_engine == "praat" and os.path.exists(PRAAT_RULES_PATH):
        detector_instance = BAMBSDetector.load_json(PRAAT_RULES_PATH)
        using_native_praat_rules = True
        model_meta = {
            "model_name": "BAMBS (Praat Native Rules)",
            "detector": detector_instance,
            "feature_names": detector_instance.feature_names,
            "test_accuracy": detector_instance.metrics.get("test_accuracy", 1.0),
            "test_auc": detector_instance.metrics.get("test_auc", 1.0),
        }
        print(f"✅ Model BAMBS (Praat Native) dimuat dari {PRAAT_RULES_PATH} | Engine: {active_engine}")
        return

    # Prioritas 2: Load langsung dari JSON rules standar (tanpa butuh joblib/sklearn)
    if os.path.exists(RULES_PATH):
        detector_instance = BAMBSDetector.load_json(RULES_PATH)
        model_meta = {
            "model_name": "BAMBS (Bio-Acoustic Multi-Boundary Scoring)",
            "detector": detector_instance,
            "feature_names": detector_instance.feature_names,
            "test_accuracy": detector_instance.metrics.get("test_accuracy", 1.0),
            "test_auc": detector_instance.metrics.get("test_auc", 1.0),
        }
        print(f"✅ Model BAMBS (JSON) dimuat dari {RULES_PATH} | Engine: {active_engine}")
        return

    # Prioritas 3 (Fallback opsional): Muat dari detector.pkl jika joblib tersedia
    if os.path.exists(MODEL_PATH):
        try:
            import joblib
            model_meta = joblib.load(MODEL_PATH)
            detector_instance = model_meta.get("detector") or model_meta.get("model")
            print(f"✅ Model BAMBS dimuat dari {MODEL_PATH} | Engine: {active_engine}")
            return
        except Exception as e:
            print(f"⚠️ Gagal memuat pickle ({e}).")

    print(f"⚠️ Model belum ditemukan di {RULES_PATH} atau {MODEL_PATH}")
    print("   Jalankan: python train_model.py")


# ─────────────────────────────────────────────
# HELPER: PREDIKSI DARI FEATURES DICT
# ─────────────────────────────────────────────

def predict_from_features(feats: dict) -> dict:
    if detector_instance is None:
        raise HTTPException(
            status_code=503,
            detail="Model BAMBS belum diload. Pastikan models/detector_rules.json tersedia."
        )

    result = detector_instance.predict(feats)
    result["audio_engine"] = feats.get("engine", active_engine)
    result["features_summary"] = {
        "duration_sec":    round(float(feats.get("duration_sec", 0.0) or 0.0), 2),
        "pitch_mean_hz":   round(float(feats.get("pitch_mean", 0.0) or 0.0), 2),
        "pitch_std_hz":    round(float(feats.get("pitch_std", 0.0) or 0.0), 2),
        "pitch_range_hz":  round(float(feats.get("pitch_range", 0.0) or 0.0), 2),
        "jitter":          round(float(feats.get("jitter", 0.0) or 0.0), 6),
        "shimmer":         round(float(feats.get("shimmer", 0.0) or 0.0), 6),
        "hnr":             round(float(feats.get("hnr", 0.0) or 0.0), 4),
        "mfcc_7_std":      round(float(feats.get("mfcc_7_std", 0.0) or 0.0), 4),
        "voiced_ratio":    round(float(feats.get("voiced_ratio", 0.0) or 0.0), 4),
        "zcr_mean":        round(float(feats.get("zcr_mean", 0.0) or 0.0), 6),
    }

    return result


# ─────────────────────────────────────────────
# ENDPOINTS
# ─────────────────────────────────────────────

@app.get("/", tags=["Health"])
@app.get("/health", tags=["Health"])
def root():
    if detector_instance is None:
        load_model()
    return {
        "status": "online",
        "service": "AI Detector Suara (GuardiVoice)",
        "algorithm": "BAMBS (Bio-Acoustic Multi-Boundary Scoring)",
        "audio_engine": active_engine,
        "native_praat_rules": using_native_praat_rules,
        "model_loaded": detector_instance is not None,
    }


@app.get("/info", tags=["Info"])
def model_info():
    if detector_instance is None:
        load_model()
    if detector_instance is None:
        return {"status": "model_not_loaded", "audio_engine": active_engine}

    return {
        "model_name": "BAMBS (Bio-Acoustic Multi-Boundary Scoring)",
        "algorithm": "BAMBS",
        "audio_engine": active_engine,
        "boundaries_count": len(KEY_BOUNDARIES),
        "boundaries_list": [b["id"] for b in KEY_BOUNDARIES],
        "boundaries_detail": detector_instance.params,
        "metrics": detector_instance.metrics or {
            "test_accuracy": model_meta.get("test_accuracy", 1.0),
            "test_auc": model_meta.get("test_auc", 1.0),
        },
    }


@app.post("/predict", tags=["Prediksi"])
async def predict_audio(file: UploadFile = File(...)):
    """
    Upload file audio (.wav .mp3 .ogg .flac .m4a .webm) dan dapatkan diagnosa 4 batasan akustik.
    """
    if detector_instance is None:
        load_model()

    allowed_ext = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aiff", ".webm"}
    ext = os.path.splitext(file.filename or "audio.wav")[-1].lower()
    if ext not in allowed_ext:
        raise HTTPException(
            status_code=400,
            detail=f"Format {ext} tidak didukung. Gunakan salah satu dari: {allowed_ext}"
        )

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            contents = await file.read()
            tmp.write(contents)
            tmp_path = tmp.name

        feats = extract_features(
            tmp_path,
            duration=MAX_AUDIO_SECONDS,
            engine=active_engine,
            native_praat=using_native_praat_rules,
        )
        if feats is None:
            raise HTTPException(status_code=422, detail="Gagal memproses file audio atau format audio tidak terbaca.")

        result = predict_from_features(feats)
        result["filename"] = file.filename

        return JSONResponse(content=result)

    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error internal server: {str(e)}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


class URLRequest(BaseModel):
    url: str
    filename: str = "audio.wav"


@app.post("/predict-url", tags=["Prediksi"])
async def predict_from_url(req: URLRequest):
    """Prediksi dari tautan/URL audio."""
    if detector_instance is None:
        load_model()

    tmp_path = None
    try:
        import httpx
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(req.url)
        if resp.status_code != 200:
            raise HTTPException(status_code=400, detail="URL audio tidak dapat diakses.")

        ext = os.path.splitext(req.filename)[-1].lower() or ".wav"
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(resp.content)
            tmp_path = tmp.name

        feats = extract_features(
            tmp_path,
            duration=MAX_AUDIO_SECONDS,
            engine=active_engine,
            native_praat=using_native_praat_rules,
        )
        if feats is None:
            raise HTTPException(status_code=422, detail="Gagal memproses file audio.")

        result = predict_from_features(feats)
        result["filename"] = req.filename
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
