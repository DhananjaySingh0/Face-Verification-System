"""Command line tools.   python -m app.cli <command>

  create-staff [--role admin|organizer]   create a login (asks for the password, never echoes it)
  purge-expired [--dry-run]               delete face templates older than RETENTION_DAYS
  calibrate <folder>                      measure FAR/FRR on YOUR photos to choose FACE_COSINE_VERIFY
  check                                   verify configuration + database connection
"""
from __future__ import annotations

import argparse
import csv
import getpass
import itertools
import sys
from pathlib import Path

from . import config, db, logic, security


def cmd_create_staff(args) -> int:
    username = (args.username or input("Username: ")).strip().lower()
    if not username or len(username) > 60:
        print("Username must be 1-60 characters.")
        return 1
    pw = getpass.getpass("Password (min 12 chars): ")
    if len(pw) < 12 or pw != getpass.getpass("Repeat password: "):
        print("Passwords differ or are shorter than 12 characters.")
        return 1
    try:
        db.execute("INSERT INTO fv_staff (username, password_hash, role) VALUES (%s,%s,%s)",
                   (username, security.hash_password(pw), args.role))
    except Exception as e:  # noqa: BLE001
        print("Could not create user (already exists?):", type(e).__name__)
        return 1
    print(f"Created {args.role} '{username}'.")
    return 0


def cmd_purge(args) -> int:
    days = max(1, config.env_int("RETENTION_DAYS", 365))
    rows = db.fetch_all("SELECT player_id FROM player_face_templates WHERE updated_at < (NOW() - INTERVAL %s DAY)", (days,))
    ids = [int(r["player_id"]) for r in rows]
    print(f"{len(ids)} template(s) older than {days} days" + (" (dry run)" if args.dry_run else ""))
    if args.dry_run:
        return 0
    for pid in ids:
        with db.tx() as c, c.cursor() as cur:   # face data + photo go; the player row stays
            cur.execute("DELETE FROM player_face_templates WHERE player_id = %s", (pid,))
            cur.execute("DELETE FROM test_photos WHERE player_id = %s", (pid,))
            cur.execute("UPDATE face_consents SET status = 'withdrawn', withdrawn_at = NOW(), withdrawn_by = 'retention_job'"
                        " WHERE player_id = %s AND status = 'granted'", (pid,))
        logic.audit("face_data_purged", actor_type="system", player_id=pid, details=f"retention_days={days}")
    print("Done.")
    return 0


def cmd_calibrate(args) -> int:
    import numpy as np
    from . import engine

    root = Path(args.folder)
    if not root.is_dir():
        print("Folder not found:", root)
        return 1
    engine.warmup()
    emb: dict[str, list] = {}
    skipped = 0
    for person in sorted(p for p in root.iterdir() if p.is_dir()):
        for img in sorted(f for f in person.iterdir() if f.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}):
            try:
                emb.setdefault(person.name, []).append(np.asarray(engine.embed(img.read_bytes())["embedding"]))
            except engine.EngineError as e:
                skipped += 1
                print(f"  skipped {person.name}/{img.name}: {e.code}")

    def cos(a, b):
        return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))

    genuine = [cos(a, b) for v in emb.values() for a, b in itertools.combinations(v, 2)]
    impostor = [cos(a, b) for (p, q) in itertools.combinations(emb, 2) for a in emb[p] for b in emb[q]]
    if not genuine or not impostor:
        print("Need at least 2 people, and 2+ photos for at least one person.")
        return 1
    g, i = np.array(genuine), np.array(impostor)
    print(f"\nPeople {len(emb)} | genuine pairs {len(g)} | impostor pairs {len(i)} | skipped photos {skipped}")
    print(f"Genuine  similarity: min {g.min():.3f} median {np.median(g):.3f} max {g.max():.3f}")
    print(f"Impostor similarity: min {i.min():.3f} median {np.median(i):.3f} max {i.max():.3f}\n")
    print("threshold   FAR (wrong person accepted)   FRR (right person rejected)")
    rows = []
    for t in np.arange(0.20, 0.96, 0.01):
        far, frr = float((i >= t).mean()), float((g < t).mean())
        rows.append((round(float(t), 2), far, frr))
        print(f"  {t:.2f}        {far * 100:8.3f}%                  {frr * 100:8.3f}%")
    with open("calibration_report.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["threshold", "far", "frr"])
        w.writerows(rows)
    print("\nWrote calibration_report.csv")
    print("A low score only sends a player to MANUAL REVIEW, so prefer a LOW FAR (e.g. <=0.1%) and accept more manual checks.")
    print(f"FAR 0.1% needs ~1000+ impostor pairs to estimate; you have {len(i)}. Check different age groups/skin tones/lighting separately.")
    print("Calibration photos are biometric data: keep them out of git and delete them when done.")
    return 0


def cmd_check(_args) -> int:
    problems = []
    for name, fn in (("FACE_ENC_KEY", config.enc_key), ("SESSION_SECRET", config.session_secret)):
        try:
            fn()
            print(f"ok   {name}")
        except RuntimeError as e:
            problems.append(name)
            print(f"FAIL {name}: {e}")
    try:
        n = db.fetch_one(f"SELECT COUNT(*) AS n FROM {config.p_tbl()}")["n"]
        print(f"ok   database reachable, players table has {n} rows")
        db.fetch_one("SELECT COUNT(*) AS n FROM player_face_templates")
        db.fetch_one("SELECT COUNT(*) AS n FROM fv_staff")
        print("ok   face tables exist (schema.sql was run)")
    except Exception as e:  # noqa: BLE001
        problems.append("db")
        print("FAIL database:", type(e).__name__, str(e)[:120])
    thr = config.env_float_or_none("FACE_COSINE_VERIFY")
    print("info FACE_COSINE_VERIFY =", thr if thr is not None else "(empty -> calibration mode, all matches go to manual review)")
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("create-staff")
    s.add_argument("--username")
    s.add_argument("--role", choices=["admin", "organizer"], default="organizer")
    s.set_defaults(fn=cmd_create_staff)
    s = sub.add_parser("purge-expired")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_purge)
    s = sub.add_parser("calibrate")
    s.add_argument("folder")
    s.set_defaults(fn=cmd_calibrate)
    s = sub.add_parser("check")
    s.set_defaults(fn=cmd_check)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
