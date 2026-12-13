"""Who may use the bot: env settings (ADMIN_IDS, ALLOWED_USER_IDS, ACCESS_MODE)
combined with runtime changes admins make (/allow, /deny), stored in StateStore."""

from __future__ import annotations

from config import Settings
from storage import StateStore


class AccessPolicy:
    def __init__(self, settings: Settings, store: StateStore) -> None:
        self.settings = settings
        self.store = store

    def is_admin(self, uid: int | None) -> bool:
        return self.settings.is_admin(uid)

    def is_blocked(self, uid: int | None) -> bool:
        return uid is not None and uid in self.store.blocked and not self.is_admin(uid)

    def is_allowed(self, uid: int | None) -> bool:
        if uid is None:
            return False
        if self.is_admin(uid):
            return True
        if self.is_blocked(uid):
            return False
        if self.settings.access_mode == "public":
            return True
        return uid in self.settings.allowed_user_ids or uid in self.store.allowed

    def role(self, uid: int | None) -> str:
        if self.is_admin(uid):
            return "admin"
        if self.is_blocked(uid):
            return "blocked"
        return "user" if self.is_allowed(uid) else "no access"

    # --- runtime changes (caller saves the store) ---

    def allow(self, uid: int) -> None:
        self.store.blocked.discard(uid)
        self.store.allowed.add(uid)

    def deny(self, uid: int) -> None:
        self.store.allowed.discard(uid)
        self.store.blocked.add(uid)

    def unblock(self, uid: int) -> None:
        self.store.blocked.discard(uid)
