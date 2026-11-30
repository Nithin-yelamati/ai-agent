"""Firebase Admin initialisation, shared by every track.

Usage:
    from app.db.firebase import get_firestore
    db = get_firestore()
    db.collection("reminders").add({...})
"""

from __future__ import annotations

from functools import lru_cache

from app.config import Settings, get_settings


@lru_cache
def _init_app(credentials_path: str, project_id: str):
    import firebase_admin
    from firebase_admin import credentials

    if firebase_admin._apps:
        return firebase_admin.get_app()
    cred = (
        credentials.Certificate(credentials_path)
        if credentials_path
        else credentials.ApplicationDefault()
    )
    options = {"projectId": project_id} if project_id else None
    return firebase_admin.initialize_app(cred, options)


def get_firestore(settings: Settings | None = None):
    """Return a google.cloud.firestore.Client (synchronous)."""
    from firebase_admin import firestore

    s = settings or get_settings()
    app = _init_app(s.firebase_credentials, s.firebase_project_id)
    return firestore.client(app)
