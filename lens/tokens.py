"""Keep signed-in people's host tokens usable for the whole Lens session.

GitLab OAuth access tokens expire two hours after sign-in, while a Lens session
lasts a week. Without renewal, every read made with an older session's token
(page loads, document reads, background sync) fails with HTTP 401.
"""

from __future__ import annotations

import threading
import time

from lens.hosts import adapter_for_host
from lens.hosts.gitlab import GitLabAdapter
from lens.store import LensStore

# Renew a little before the token actually expires, so a request that starts
# just before expiry does not fail halfway through.
REFRESH_MARGIN_SECONDS = 300

_locks_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}


def _lock_for(session_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(session_id, threading.Lock())


def _needs_refresh(token_expires_at: int) -> bool:
    return bool(token_expires_at) and token_expires_at - time.time() <= REFRESH_MARGIN_SECONDS


def fresh_session_token(store: LensStore, session_id: str, public_url: str) -> str:
    """The session's host token, renewed first if it has expired or is about to.

    Returns the stored token unchanged when it does not expire, the host is
    not GitLab, there is no refresh token, or renewal fails (the caller then
    gets the host's own error, as before).
    """
    sess = store.get_session(session_id)
    if sess is None:
        return ""
    if not _needs_refresh(int(sess.get("token_expires_at") or 0)):
        return str(sess.get("user_token") or "")
    host = store.get_host(int(sess["host_id"]))
    if host is None or host.get("kind") != "gitlab":
        return str(sess.get("user_token") or "")

    # GitLab refresh tokens are single-use: only one thread may spend it.
    with _lock_for(session_id):
        sess = store.get_session(session_id) or sess
        if not _needs_refresh(int(sess.get("token_expires_at") or 0)):
            return str(sess.get("user_token") or "")  # renewed by another thread
        refresh_token = store.get_session_refresh_token(session_id)
        if not refresh_token:
            return str(sess.get("user_token") or "")
        adapter = adapter_for_host(host)
        assert isinstance(adapter, GitLabAdapter)
        try:
            data = adapter.refresh_oauth_token(refresh_token, public_url)
        except Exception:
            # Another Lens process may have renewed it with the same refresh
            # token; use what is stored now.
            latest = store.get_session(session_id) or sess
            return str(latest.get("user_token") or "")
        store.update_session_tokens(
            session_id,
            data["access_token"],
            data.get("refresh_token") or refresh_token,
            int(data.get("expires_at") or 0),
        )
        return str(data["access_token"])
