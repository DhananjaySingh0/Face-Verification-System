"""
Face engine: image decoding, DeepFace/FaceNet512 embedding, cosine comparison.

- Images are decoded in memory (Pillow). NOTHING is written to disk.
- Exactly one face must be found, otherwise a stable error code is raised.
- DeepFace is imported lazily so the API can start (and be tested) without TensorFlow.
"""
from __future__ import annotations

import io
import logging
import os
import threading
import warnings

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from . import config  # noqa: F401  (loads the .env file first)

log = logging.getLogger("face_engine")

MODEL_NAME = "Facenet512"
EMBED_DIM = 512
DETECTOR = os.environ.get("FACE_DETECTOR", "retinaface")
ANTI_SPOOF = os.environ.get("FACE_ANTI_SPOOF", "false").strip().lower() in ("1", "true", "yes", "on")
MIN_FACE_CONFIDENCE = float(os.environ.get("FACE_MIN_CONFIDENCE", "0.90"))
MIN_FACE_PX = int(os.environ.get("FACE_MIN_FACE_PX", "80"))
PICK_LARGEST = os.environ.get("FACE_PICK_LARGEST", "false").strip().lower() in ("1", "true", "yes", "on")
MAX_SIDE = int(os.environ.get("FACE_MAX_SIDE", "1280"))

Image.MAX_IMAGE_PIXELS = 40_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)

_lock = threading.Lock()  # TensorFlow inference is serialised per process


class EngineError(Exception):
    """Error with a stable machine-readable code and a user-facing message."""

    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def decode_image(data: bytes) -> np.ndarray:
    """bytes -> BGR uint8 array (the format DeepFace expects for numpy input)."""
    try:
        probe = Image.open(io.BytesIO(data))
        probe.verify()  # integrity check; the object is unusable afterwards
        img = Image.open(io.BytesIO(data))
        if img.format not in ("JPEG", "PNG", "WEBP"):
            raise EngineError("bad_image", "Only JPEG, PNG or WebP images are accepted.", 415)
        img = ImageOps.exif_transpose(img).convert("RGB")
    except EngineError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning,
            OSError, SyntaxError, ValueError):
        raise EngineError("bad_image", "File is not a valid image.", 400)

    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return np.ascontiguousarray(np.asarray(img)[:, :, ::-1])  # RGB -> BGR


def precheck(data: bytes) -> None:
    """Cheap server-side validation BEFORE running the model (never trust the browser's file type)."""
    try:
        img = Image.open(io.BytesIO(data))
        fmt, (w, h) = img.format, img.size
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise EngineError("bad_image", "File is not a valid image.", 422)
    if fmt not in ("JPEG", "PNG", "WEBP"):
        raise EngineError("bad_image", "Only JPEG, PNG or WebP images are allowed.", 422)
    if w < 200 or h < 200:
        raise EngineError("bad_image", "Image is too small. Use at least 200x200 pixels.", 422)
    if w > 8000 or h > 8000:
        raise EngineError("bad_image", "Image resolution is too large.", 422)


def warmup() -> None:
    """Load weights once at start-up (first run downloads them to ~/.deepface/weights)."""
    from deepface import DeepFace  # heavy import

    dummy = np.full((224, 224, 3), 127, dtype=np.uint8)
    DeepFace.represent(
        img_path=dummy, model_name=MODEL_NAME, detector_backend=DETECTOR,
        enforce_detection=False, align=True,
    )
    if ANTI_SPOOF:
        try:  # a flat grey image will be flagged as spoof -> ValueError is fine, it means the model loaded
            DeepFace.represent(
                img_path=dummy, model_name=MODEL_NAME, detector_backend=DETECTOR,
                enforce_detection=False, align=True, anti_spoofing=True,
            )
        except ValueError:
            pass
    log.info("Model ready: %s, detector=%s, anti_spoof=%s", MODEL_NAME, DETECTOR, ANTI_SPOOF)


ENROLL_MIN_FACE_PX = int(os.environ.get("FACE_ENROLL_MIN_FACE_PX", "120"))
ENROLL_MIN_CONFIDENCE = float(os.environ.get("FACE_ENROLL_MIN_CONFIDENCE", "0.95"))


def embed(data: bytes, strict: bool = False) -> dict:
    """Return the embedding of the single face in the image or raise EngineError.
    strict=True is used when REGISTERING: a weak photo would make every later check fail, so the bar is higher."""
    from deepface import DeepFace

    img = decode_image(data)
    kwargs = {"anti_spoofing": True} if ANTI_SPOOF else {}
    try:
        with _lock:
            results = DeepFace.represent(
                img_path=img, model_name=MODEL_NAME, detector_backend=DETECTOR,
                enforce_detection=True, align=True, **kwargs,
            )
    except ValueError as exc:
        msg = str(exc).lower()
        if "spoof" in msg:
            raise EngineError("spoof_suspected", "Possible presentation attack (image/screen). Needs manual check.")
        if "could not be detected" in msg or ("face" in msg and "detect" in msg):
            raise EngineError("no_face", "No face detected. Improve lighting and face the camera.")
        log.error("DeepFace ValueError: %s", type(exc).__name__)
        raise EngineError("inference_failed", "Face processing failed.", 500)
    except Exception as exc:  # noqa: BLE001 - never leak internals to the caller
        log.error("DeepFace failure: %s", type(exc).__name__)
        raise EngineError("inference_failed", "Face processing failed.", 500)

    min_conf = max(MIN_FACE_CONFIDENCE, ENROLL_MIN_CONFIDENCE) if strict else MIN_FACE_CONFIDENCE
    faces = [r for r in results if float(r.get("face_confidence", 1.0) or 0.0) >= min_conf]
    if len(faces) == 0:
        raise EngineError("no_face", "No clear face detected. Improve lighting and face the camera.")
    if len(faces) > 1:
        if not PICK_LARGEST:
            raise EngineError("multiple_faces", "More than one face detected. Only the player should be in the frame.")
        # several faces (people/posters behind): use the one closest to the camera = largest area
        faces.sort(key=lambda r: int((r.get("facial_area") or {}).get("w", 0)) * int((r.get("facial_area") or {}).get("h", 0)),
                   reverse=True)

    face = faces[0]
    area = face.get("facial_area") or {}
    if min(int(area.get("w", 10**6)), int(area.get("h", 10**6))) < (max(MIN_FACE_PX, ENROLL_MIN_FACE_PX) if strict else MIN_FACE_PX):
        raise EngineError("face_too_small", "Face is too small. Move closer to the camera.")

    emb = [float(x) for x in face["embedding"]]
    if len(emb) != EMBED_DIM:
        raise EngineError("inference_failed", "Unexpected embedding size.", 500)

    return {
        "embedding": emb,
        "face_confidence": round(float(face.get("face_confidence", 1.0) or 0.0), 4),
        "model": MODEL_NAME,
        "detector": DETECTOR,
    }


def embed_frames(frames: list[bytes], strict: bool = False) -> dict:
    """Average the embeddings of a short burst, so one blurred or blinking frame matters less.
    Frames without a usable face are skipped; if none is usable, the first frame's error is raised."""
    good, first_error = [], None
    for data in frames:
        try:
            good.append(embed(data, strict))
        except EngineError as e:
            first_error = first_error or e
    if not good:
        raise first_error
    vecs = np.asarray([g["embedding"] for g in good], dtype=np.float64)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    return {**good[0], "embedding": vecs.mean(axis=0).tolist()}


def cosine_scores(probe: list[float], candidates: list[list[float]]) -> np.ndarray:
    """Cosine similarity of probe against each candidate (1.0 = identical direction)."""
    p = np.asarray(probe, dtype=np.float64)
    c = np.asarray(candidates, dtype=np.float64)
    pn = np.linalg.norm(p)
    cn = np.linalg.norm(c, axis=1)
    denom = pn * cn
    sims = np.zeros(len(c))
    ok = denom > 0
    sims[ok] = (c[ok] @ p) / denom[ok]
    return sims
