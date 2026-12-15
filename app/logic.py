"""Audit log helper."""
from __future__ import annotations

from . import db


# ----------------------------------------------------------------------- audit
def audit(action: str, *, actor_type: str, actor_id: int | None = None, player_id: int | None = None,
          details: str = "", ip: str | None = None) -> None:
    """NEVER put images, embeddings, keys or personal data in `details` - codes and numbers only."""
    try:
        db.execute(
            "INSERT INTO audit_log (actor_type, actor_id, action, player_id, details, ip) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (actor_type, actor_id, action[:60], player_id, details[:500] or None, ip),
        )
    except Exception:  # noqa: BLE001 - audit must never break the request
        pass
