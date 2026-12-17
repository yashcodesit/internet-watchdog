import secrets
from collections import OrderedDict
from threading import BoundedSemaphore, Lock
from time import monotonic

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher(type=Type.ID, memory_cost=65536, time_cost=3, parallelism=2)
_slots = BoundedSemaphore(2)
_dummy = _hasher.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    with _slots:
        return _hasher.hash(password)


def password_matches(password: str, stored: str | None) -> bool:
    # Do comparable hashing work even when the email is unknown.
    with _slots:
        try:
            return _hasher.verify(stored or _dummy, password) and bool(stored)
        except (InvalidHashError, VerificationError):
            return False


class AttemptLimiter:
    """Bounded, process-local counters for the single-server development setup."""

    def __init__(self):
        self._windows: OrderedDict[str, tuple[float, int]] = OrderedDict()
        self._lock = Lock()

    def allow(self, key: str, limit: int) -> bool:
        with self._lock:
            now = monotonic()
            while self._windows and next(iter(self._windows.values()))[0] <= now:
                self._windows.popitem(last=False)
            if key not in self._windows and len(self._windows) >= 10000:
                return False
            deadline, count = self._windows.get(key, (now + 60, 0))
            if count >= limit:
                return False
            self._windows[key] = deadline, count + 1
            return True
