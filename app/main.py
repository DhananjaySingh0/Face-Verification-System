"""Face verification & attendance web app (FastAPI + Jinja2 + MySQL).

Run:  uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import io
import re
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from PIL import Image
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware

from . import config, db, engine, logic, security
from .security import ApiError, require_csrf

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    config.enc_key()          # fail fast if the encryption key is missing/invalid
    if os.environ.get("FACE_SKIP_WARMUP") != "1":
        await run_in_threadpool(engine.warmup)   # model is loaded ONCE here, not per request
    yield


app = FastAPI(title="PCL Face Verification", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class BodyLimit(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        limit = config.env_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024) + 256 * 1024
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > limit:
            return JSONResponse({"ok": False, "error": "too_large", "message": "Upload too large."}, status_code=413)
        return await call_next(request)


# Order matters: last added = outermost. Session must wrap everything that touches request.session.
app.add_middleware(BodyLimit)
app.add_middleware(security.SecurityHeaders)
app.add_middleware(
    SessionMiddleware, secret_key=config.session_secret(), session_cookie="fv_session",
    max_age=8 * 3600, same_site="lax", https_only=config.is_production(),
)
app.mount("/static", StaticFiles(directory=str(config.ROOT / "static")), name="static")
templates = Jinja2Templates(directory=str(config.ROOT / "templates"))


# ----------------------------------------------------------------- helpers
class AuthError(Exception):
    def __init__(self, status: int):
        self.status = status


def get_staff(request: Request) -> dict | None:
    sid = request.session.get("staff_id")
    if not sid:
        if config.env_bool("AUTH_DISABLED", False):   # test mode: no login, act as the first admin
            return db.fetch_one("SELECT id, username, role FROM fv_staff WHERE role = 'admin' AND active = 1 ORDER BY id LIMIT 1")
        return None
    return db.fetch_one("SELECT id, username, role FROM fv_staff WHERE id = %s AND active = 1", (sid,))


def _staff_dep(level: str):
    def dep(request: Request) -> dict:
        s = get_staff(request)
        if not s:
            raise AuthError(401)
        if level == "admin" and s["role"] != "admin":
            raise AuthError(403)
        return s
    return dep


organizer = _staff_dep("organizer")   # organizer + admin
admin_only = _staff_dep("admin")


def flash(request: Request, kind: str, msg: str) -> None:
    request.session.setdefault("flash", [])
    request.session["flash"] = request.session["flash"] + [{"type": kind, "msg": msg}]


def render(request: Request, name: str, status: int = 200, **ctx):
    ctx.update(
        csrf=security.csrf_token(request),
        flashes=request.session.pop("flash", []),
        calibration=config.env_float_or_none("FACE_COSINE_VERIFY") is None,
        staff=ctx.get("staff"),
    )
    return templates.TemplateResponse(request, name, ctx, status_code=status)


def ip_of(request: Request) -> str:
    return (request.client.host if request.client else "")[:45]


def log_audit(request: Request, action: str, staff: dict | None, **kw) -> None:
    logic.audit(action, actor_type="admin" if staff else "player", actor_id=staff["id"] if staff else None,
                ip=ip_of(request), **kw)


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "error": exc.error, "message": exc.message}, status_code=exc.status)
    return render(request, "message.html", exc.status, title="Error", message=exc.message)


@app.exception_handler(AuthError)
async def auth_error_handler(request: Request, exc: AuthError):
    if request.url.path.startswith("/api/"):
        msg = "Please log in again." if exc.status == 401 else "Not allowed for your role."
        return JSONResponse({"ok": False, "error": "login_required" if exc.status == 401 else "forbidden",
                             "message": msg}, status_code=exc.status)
    if exc.status == 401:
        return RedirectResponse("/login", status_code=303)
    return render(request, "message.html", 403, title="Forbidden", message="Your role cannot open this page.",
                  staff=get_staff(request))


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.error("Unhandled %s on %s", type(exc).__name__, request.url.path)  # no request data is logged
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "outcome": "service_error", "manual_allowed": True,
                             "message": "Internal error. Use a manual ID check for this player."}, status_code=500)
    return render(request, "message.html", 500, title="Error", message="Something went wrong. Nothing was changed.")


def read_image(image: UploadFile | None) -> bytes:
    """Server-side upload validation: size, real image type (Pillow), dimensions. Nothing touches disk."""
    if image is None:
        raise ApiError(422, "bad_image", "No image received.")
    maxb = config.env_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024)
    data = image.file.read(maxb + 1)
    if not data:
        raise ApiError(422, "bad_image", "Could not read the image.")
    if len(data) > maxb:
        raise ApiError(422, "bad_image", f"Image must be smaller than {maxb / 1048576:.1f} MB.")
    try:
        engine.precheck(data)
    except engine.EngineError as e:
        raise ApiError(422, "bad_image", e.message)
    return data


# ------------------------------------------------------------ login / logout
@app.get("/")
def home(request: Request):
    return RedirectResponse("/register" if get_staff(request) else "/player-register", status_code=303)


@app.get("/login")
def login_page(request: Request):
    return render(request, "login.html", title="Login")


@app.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""), _c=Depends(require_csrf)):
    uname = username.strip().lower()[:60]
    keys = [f"ip:{ip_of(request)}", f"user:{uname}"]
    if any(security.throttled(k) for k in keys):
        flash(request, "error", "Too many attempts. Wait 10 minutes and try again.")
        return RedirectResponse("/login", status_code=303)
    row = db.fetch_one("SELECT id, password_hash, role FROM fv_staff WHERE username = %s AND active = 1", (uname,))
    if not security.verify_password(row["password_hash"] if row else None, password):
        for k in keys:
            security.record_failure(k)
        logic.audit("login_failed", actor_type="system", ip=ip_of(request))
        flash(request, "error", "Wrong username or password.")
        return RedirectResponse("/login", status_code=303)
    for k in keys:
        security.clear_failures(k)
    request.session.clear()                      # new session on login
    request.session["staff_id"] = row["id"]
    logic.audit("login", actor_type="admin", actor_id=row["id"], ip=ip_of(request))
    return RedirectResponse("/register", status_code=303)


@app.post("/logout")
def logout(request: Request, _c=Depends(require_csrf)):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


def _load_player(player_id: int) -> dict | None:
    return db.fetch_one(f"SELECT {config.p_id()} AS id, {config.p_name()} AS name FROM {config.p_tbl()}"
                        f" WHERE {config.p_id()} = %s", (player_id,))


# ------------------------------------------------------------ simple register + match
REVIEW_BAND = 0.10     # scores within this distance below the threshold go to a manual check
MAX_EXTRA_FRAMES = 2   # the camera sends one photo plus this many follow-up frames


@app.get("/register")
def register_page(request: Request, staff=Depends(organizer)):
    return render(request, "register.html", title="Register", active="register", staff=staff, public=False,
                  api_url="/api/register",
                  max_bytes=config.env_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024))


@app.post("/api/register")
def api_register(request: Request, name: str = Form(""), phone: str = Form(""),
                 image: UploadFile | None = File(None), extra: list[UploadFile] = File([]),
                 staff=Depends(organizer), _c=Depends(require_csrf)):
    return _register_player(request, staff, name, phone, image, extra)


@app.get("/player-register")
def player_register_page(request: Request):
    """Public page (no login): the player registers themselves."""
    return render(request, "register.html", title="Player Registration", staff=None, public=True,
                  api_url="/api/player-register", max_bytes=config.env_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024))


@app.post("/api/player-register")
def api_player_register(request: Request, name: str = Form(""), phone: str = Form(""),
                        image: UploadFile | None = File(None), extra: list[UploadFile] = File([]),
                        _c=Depends(require_csrf)):
    key = f"selfreg:{ip_of(request)}"
    if security.throttled(key, limit=15, window=3600):      # max 15 registrations per hour per device
        raise ApiError(429, "too_many", "Too many registrations from this device. Please try again later.")
    out = _register_player(request, None, name, phone, image, extra)
    security.record_failure(key)                             # counts every successful registration
    return out


def _register_player(request: Request, staff, name: str, phone: str, image, extra):
    name = " ".join(name.split())[:100]
    if len(name) < 2:
        raise ApiError(422, "bad_name", "Please type the player's name.")
    digits = "".join(ch for ch in phone if ch.isdigit())
    m = re.fullmatch(r"(91|977|880|94|92|971|1|44|61)(\d{6,12})", digits) if phone.strip().startswith("+") else None
    if not m:
        raise ApiError(422, "bad_phone", "Please choose the country code and type a valid mobile number.")
    cc, num = m.groups()
    if cc == "91" and (not re.fullmatch(r"[6-9]\d{9}", num) or len(set(num)) < 4):
        raise ApiError(422, "bad_phone", "Please type a real 10-digit mobile number.")
    phone = "+" + cc + num
    data = read_image(image)
    frames = [data] + [read_image(f) for f in extra[:MAX_EXTRA_FRAMES]]
    try:
        res = engine.embed_frames(frames, strict=True)
    except engine.EngineError as e:
        raise ApiError(422 if e.status < 500 else 502, e.code, e.message)
    buf = io.BytesIO()   # keep the photo itself too (normalised to JPEG so it always displays)
    Image.open(io.BytesIO(data)).convert("RGB").save(buf, "JPEG", quality=92)
    photo = buf.getvalue()
    del data
    with db.tx() as c, c.cursor() as cur:
        cur.execute(f"INSERT INTO {config.p_tbl()} ({config.p_name()}, phone) VALUES (%s, %s)", (name, phone))
        pid = cur.lastrowid
        cur.execute("REPLACE INTO test_photos (player_id, photo) VALUES (%s,%s)", (pid, photo))
        cur.execute("INSERT INTO face_consents (player_id, consent_version, consenter_type, status, granted_ip_hash)"
                    " VALUES (%s,%s,'self','granted',%s)",
                    (pid, config.env("CONSENT_VERSION", "v1"), security.ip_hash(ip_of(request))))
        consent_id = cur.lastrowid
        cur.execute(
            "INSERT INTO player_face_templates (player_id, consent_id, embedding_enc, key_version, model_name, detector,"
            " embedding_dim, face_confidence, duplicate_status, enrolled_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'none',%s)",
            (pid, consent_id, security.encrypt_embedding(res["embedding"], pid),
             config.env_int("FACE_ENC_KEY_VERSION", 1), res["model"], res["detector"],
             len(res["embedding"]), res["face_confidence"], staff["id"] if staff else None))
    log_audit(request, "face_enrolled", staff, player_id=pid, details="simple_register" if staff else "self_register")
    return {"ok": True, "player_id": pid, "name": name, "message": f"{name} registered (ID {pid})."}


@app.get("/player-verify")
def match_page(request: Request, staff=Depends(organizer)):
    return render(request, "match.html", title="Player Identification", active="match", staff=staff,
                  max_bytes=config.env_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024))


@app.get("/players")
def players_page(request: Request, staff=Depends(organizer)):
    return render(request, "players.html", title="All Players", active="players", staff=staff)


@app.get("/api/players")
def api_players(staff=Depends(organizer)):
    """List of registered players for the All Players page (newest first)."""
    rows = db.fetch_all(
        f"SELECT p.{config.p_id()} AS id, p.{config.p_name()} AS name, p.phone AS phone,"
        f" (SELECT COUNT(*) FROM test_photos x WHERE x.player_id = p.{config.p_id()}) AS has_photo"
        f" FROM {config.p_tbl()} p ORDER BY p.{config.p_id()} DESC LIMIT 500")
    return {"ok": True, "players": [{"id": r["id"], "name": r["name"], "phone": r["phone"] or "",
                                     "photo": bool(r["has_photo"])} for r in rows]}


@app.post("/api/player/{player_id}/delete")
def api_player_delete(request: Request, player_id: int, staff=Depends(admin_only), _c=Depends(require_csrf)):
    """Admin only: remove the player with the face data, consent record and stored photo."""
    if not _load_player(player_id):
        raise ApiError(404, "no_such_id", f"ID {player_id} is not registered.")
    with db.tx() as c, c.cursor() as cur:
        for table in ("test_photos", "player_face_templates", "face_consents"):
            cur.execute(f"DELETE FROM {table} WHERE player_id = %s", (player_id,))
        cur.execute(f"DELETE FROM {config.p_tbl()} WHERE {config.p_id()} = %s", (player_id,))
    log_audit(request, "player_deleted", staff, player_id=player_id)
    return {"ok": True, "message": f"Player {player_id} deleted."}


@app.get("/api/player/{player_id}")
def api_player(player_id: int, staff=Depends(organizer)):
    """Details shown as soon as an ID is typed on the Verify page."""
    row = db.fetch_one(f"SELECT * FROM {config.p_tbl()} WHERE {config.p_id()} = %s", (player_id,))
    if not row:
        raise ApiError(404, "no_such_id", f"ID {player_id} is not registered.")
    has_face = db.fetch_one("SELECT COUNT(*) AS n FROM player_face_templates WHERE player_id = %s", (player_id,))["n"]
    has_photo = db.fetch_one("SELECT COUNT(*) AS n FROM test_photos WHERE player_id = %s", (player_id,))["n"]
    # every column of the player's row is returned, so any field added later shows up automatically
    fields = [{"key": k, "value": "" if v is None else str(v)} for k, v in row.items()]
    return {"ok": True, "fields": fields, "registered_face": bool(has_face),
            "photo_url": f"/photo-test/image/{player_id}" if has_photo else None}


@app.post("/api/match")
def api_match(request: Request, player_id: int | None = Form(None), image: UploadFile | None = File(None),
              extra: list[UploadFile] = File([]), staff=Depends(organizer), _c=Depends(require_csrf)):
    """Live photo -> compare with ALL registered faces -> best match (or none)."""
    data = read_image(image)
    frames = [data] + [read_image(f) for f in extra[:MAX_EXTRA_FRAMES]]
    try:
        probe = engine.embed_frames(frames)["embedding"]
    except engine.EngineError as e:
        raise ApiError(422 if e.status < 500 else 502, e.code, e.message)
    rows = db.fetch_all(   # always every template: a wrong typed ID can then be told apart from "not registered"
        f"SELECT t.player_id AS id, t.embedding_enc, p.{config.p_name()} AS name, p.phone AS phone"
        f" FROM player_face_templates t JOIN {config.p_tbl()} p ON p.{config.p_id()} = t.player_id")
    if player_id and not any(int(r["id"]) == player_id for r in rows):
        raise ApiError(404, "no_such_id", f"ID {player_id} is not registered.")
    ids, names, vecs = [], [], []
    phones = {}
    for r in rows:
        try:
            vecs.append(security.decrypt_embedding(bytes(r["embedding_enc"]), int(r["id"])).tolist())
            ids.append(int(r["id"])); names.append(r["name"]); phones[int(r["id"])] = r["phone"]
        except Exception:  # noqa: BLE001
            log.error("match: skipped an unreadable template")
    if not vecs:
        raise ApiError(422, "nobody_registered", "Nobody is registered yet. Register a player first.")
    if player_id and player_id not in ids:
        raise ApiError(422, "template_unreadable", f"The face data for ID {player_id} cannot be read. Register this player again.")
    sims = engine.cosine_scores(probe, vecs)
    threshold = config.env_float_or_none("FACE_COSINE_VERIFY") or TEST_DEFAULT_THRESHOLD
    review_from = threshold - REVIEW_BAND
    best = int(sims.argmax())
    best_row = {}                                    # a player can have several templates: the best one counts
    for i, pid in enumerate(ids):
        if pid not in best_row or sims[i] > sims[best_row[pid]]:
            best_row[pid] = i
    target = best_row[player_id] if player_id and player_id in best_row else best   # the typed ID, else the closest face
    score = float(sims[target])
    matched = score >= threshold
    other = None   # typed ID did not match, but the face clearly belongs to somebody else
    if player_id and not matched and ids[best] != player_id and float(sims[best]) >= threshold:
        other = {"player_id": ids[best], "name": names[best], "phone": phones.get(ids[best]), "score": round(float(sims[best]), 4)}
    review = (not matched) and other is None and score >= review_from   # close, but not enough: a human decides
    log_audit(request, "match_search", staff, player_id=ids[target] if matched else None,
              details=f"best_score={score:.4f} matched={matched} review={review} other={bool(other)}")
    return {"ok": True, "match": matched, "score": round(score, 4), "threshold": threshold,
            "player_id": ids[target] if matched else None, "name": names[target] if matched else None,
            "phone": phones.get(ids[target]) if matched else None, "checked_id": player_id,
            "review": review, "candidate_id": ids[target] if review else None,
            "candidate_name": names[target] if review else None, "other": other}


MAX_TEMPLATES = 5   # per player; adding one more replaces the oldest


@app.post("/api/player/{player_id}/add-photo")
def api_add_photo(request: Request, player_id: int, image: UploadFile | None = File(None),
                  extra: list[UploadFile] = File([]), staff=Depends(organizer), _c=Depends(require_csrf)):
    """Staff confirmed 'same person' after a close match: keep this photo's face data too, so the next check is easier."""
    if not _load_player(player_id):
        raise ApiError(404, "no_such_id", f"ID {player_id} is not registered.")
    frames = [read_image(image)] + [read_image(f) for f in extra[:MAX_EXTRA_FRAMES]]
    try:
        new = engine.embed_frames(frames, strict=True)
    except engine.EngineError as e:
        raise ApiError(422 if e.status < 500 else 502, e.code, e.message)
    rows = db.fetch_all("SELECT id, consent_id, embedding_enc FROM player_face_templates WHERE player_id = %s ORDER BY id", (player_id,))
    if not rows:
        raise ApiError(422, "no_face_registered", f"ID {player_id} has no registered face.")
    old = []
    for r in rows:
        try:
            old.append(security.decrypt_embedding(bytes(r["embedding_enc"]), player_id).tolist())
        except Exception:  # noqa: BLE001
            log.error("add-photo: skipped an unreadable template")
    threshold = config.env_float_or_none("FACE_COSINE_VERIFY") or TEST_DEFAULT_THRESHOLD
    if not old or float(engine.cosine_scores(new["embedding"], old).max()) < threshold - REVIEW_BAND - 0.05:
        raise ApiError(422, "not_same_person", "This photo is too different from the registered face, so it was not saved.")
    with db.tx() as c, c.cursor() as cur:
        if len(rows) >= MAX_TEMPLATES:
            cur.execute("DELETE FROM player_face_templates WHERE id = %s", (rows[0]["id"],))
        cur.execute(
            "INSERT INTO player_face_templates (player_id, consent_id, embedding_enc, key_version, model_name, detector,"
            " embedding_dim, face_confidence, duplicate_status, enrolled_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'none',%s)",
            (player_id, rows[-1]["consent_id"], security.encrypt_embedding(new["embedding"], player_id),
             config.env_int("FACE_ENC_KEY_VERSION", 1), new["model"], new["detector"], len(new["embedding"]),
             new["face_confidence"], staff["id"]))
    log_audit(request, "face_photo_added", staff, player_id=player_id)
    return {"ok": True, "message": f"Saved. ID {player_id} now has {min(len(rows) + 1, MAX_TEMPLATES)} face records."}


# ------------------------------------------------------------ player photo + threshold
TEST_DEFAULT_THRESHOLD = 0.60


@app.get("/photo-test/image/{player_id}")
def photo_test_image(player_id: int, staff=Depends(organizer)):
    row = db.fetch_one("SELECT photo FROM test_photos WHERE player_id = %s", (player_id,))
    if not row:
        return Response(status_code=404)
    return Response(content=row["photo"], media_type="image/jpeg", headers={"Cache-Control": "no-store"})
