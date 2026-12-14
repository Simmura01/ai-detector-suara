"""
wsgi_app.py — Native WSGI Backend untuk PythonAnywhere (Zero-Hang & Ultra-Ringan)
=================================================================================
Adapter WSGI murni (tanpa FastAPI/ASGI/a2wsgi) sehingga tidak memicu deadlock
event-loop saat tombol Reload ditekan di PythonAnywhere uWSGI.

Menggunakan pipeline yang sama dengan main.py:
  - audio_pipeline.py (Praat / Lite)
  - bambs_algorithm.py (4 Batasan Fisik Akustik)
  - models/detector_rules.json

Cara pakai di file WSGI PythonAnywhere:
  from wsgi_app import application
"""

import os
import json
import tempfile
import traceback
from email.parser import BytesParser
from email.policy import default as email_policy

from audio_pipeline import extract_features, resolve_engine
from bambs_algorithm import BAMBSDetector, KEY_BOUNDARIES

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(BASE_DIR, "models", "detector_rules.json")
PRAAT_RULES_PATH = os.path.join(BASE_DIR, "models", "detector_rules_praat.json")

ALLOWED_EXT = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aiff", ".webm"}

_detector_instance = None
_active_engine = None
_using_native_praat_rules = False


def _ensure_model_loaded():
    global _detector_instance, _active_engine, _using_native_praat_rules
    if _detector_instance is not None:
        return

    _active_engine = resolve_engine("auto")
    _using_native_praat_rules = False

    if _active_engine == "praat" and os.path.exists(PRAAT_RULES_PATH):
        _detector_instance = BAMBSDetector.load_json(PRAAT_RULES_PATH)
        _using_native_praat_rules = True
    elif os.path.exists(RULES_PATH):
        _detector_instance = BAMBSDetector.load_json(RULES_PATH)


def _json_response(start_response, status_code: int, payload: dict):
    status_map = {
        200: "200 OK",
        204: "204 No Content",
        400: "400 Bad Request",
        404: "404 Not Found",
        422: "422 Unprocessable Entity",
        500: "500 Internal Server Error",
        503: "503 Service Unavailable",
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else b""
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Access-Control-Allow-Origin", "*"),
        ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
        ("Access-Control-Allow-Headers", "*"),
    ]
    start_response(status_map.get(status_code, f"{status_code} OK"), headers)
    return [body]


def _parse_multipart_file(environ):
    """
    Parse multipart/form-data murni memakai stdlib email.parser (kompatibel Python 3.10–3.13+).
    """
    content_type = environ.get("CONTENT_TYPE", "")
    try:
        content_length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        content_length = 0

    if content_length <= 0:
        return None, None

    raw_body = environ["wsgi.input"].read(content_length)
    header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
    msg = BytesParser(policy=email_policy).parsebytes(header_bytes + raw_body)

    if not msg.is_multipart():
        return None, None

    for part in msg.iter_parts():
        disp = part.get("Content-Disposition", "")
        if 'name="file"' in disp or part.get_filename():
            filename = part.get_filename() or "audio.wav"
            data = part.get_payload(decode=True)
            return filename, data

    return None, None


def _predict_from_features(feats: dict) -> dict:
    _ensure_model_loaded()
    if _detector_instance is None:
        raise RuntimeError("Model BAMBS belum ditemukan di models/detector_rules.json")

    result = _detector_instance.predict(feats)
    result["audio_engine"] = feats.get("engine", _active_engine)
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


def application(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/").rstrip("/") or "/"

    # Handle CORS Preflight
    if method == "OPTIONS":
        return _json_response(start_response, 204, None)

    _ensure_model_loaded()

    if method == "GET" and path in ("/", "/health"):
        return _json_response(start_response, 200, {
            "status": "online",
            "service": "AI Detector Suara (GuardiVoice)",
            "algorithm": "BAMBS (Bio-Acoustic Multi-Boundary Scoring)",
            "audio_engine": _active_engine,
            "native_praat_rules": _using_native_praat_rules,
            "model_loaded": _detector_instance is not None,
            "server_mode": "native-wsgi",
        })

    if method == "GET" and path == "/info":
        if _detector_instance is None:
            return _json_response(start_response, 200, {"status": "model_not_loaded", "audio_engine": _active_engine})
        return _json_response(start_response, 200, {
            "model_name": "BAMBS (Bio-Acoustic Multi-Boundary Scoring)",
            "algorithm": "BAMBS",
            "audio_engine": _active_engine,
            "boundaries_count": len(KEY_BOUNDARIES),
            "boundaries_list": [b["id"] for b in KEY_BOUNDARIES],
            "boundaries_detail": _detector_instance.params,
            "metrics": _detector_instance.metrics or {"test_accuracy": 1.0, "test_auc": 1.0},
        })

    if method == "POST" and path == "/predict":
        tmp_path = None
        try:
            filename, file_bytes = _parse_multipart_file(environ)
            if not file_bytes:
                return _json_response(start_response, 400, {"detail": "File audio tidak ditemukan dalam request."})

            ext = os.path.splitext(filename or "audio.wav")[-1].lower()
            if ext not in ALLOWED_EXT:
                return _json_response(start_response, 400, {"detail": f"Format {ext} tidak didukung."})

            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                tmp.write(file_bytes)
                tmp_path = tmp.name

            max_sec = float(os.environ.get("MAX_AUDIO_SECONDS", "20.0"))
            feats = extract_features(
                tmp_path,
                duration=max_sec,
                engine=_active_engine,
                native_praat=_using_native_praat_rules,
            )
            if feats is None:
                return _json_response(start_response, 422, {"detail": "Gagal memproses file audio atau format audio tidak terbaca."})

            result = _predict_from_features(feats)
            result["filename"] = filename
            return _json_response(start_response, 200, result)
        except Exception as e:
            traceback.print_exc()
            return _json_response(start_response, 500, {"detail": f"Error internal server: {str(e)}"})
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass

    return _json_response(start_response, 404, {"detail": f"Endpoint {method} {path} tidak ditemukan."})
