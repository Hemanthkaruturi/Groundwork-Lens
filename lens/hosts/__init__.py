"""Host adapter factory."""

from __future__ import annotations

from typing import Any, Callable

from lens.hosts.base import HostAdapter
from lens.hosts.github import GitHubAdapter
from lens.hosts.gitlab import GitLabAdapter
from lens.hosts.local_git import LocalGitAdapter

_EXTRA_ADAPTERS: dict[str, Callable[[dict[str, Any]], HostAdapter]] = {}


def register_host_adapter(kind: str, factory: Callable[[dict[str, Any]], HostAdapter]) -> None:
    """Let an extension add a host kind, or replace a built-in one, without editing this file."""
    _EXTRA_ADAPTERS[kind] = factory


def adapter_for_host(host: dict[str, Any]) -> HostAdapter:
    """Instantiate the appropriate HostAdapter from a database host row."""
    kind = host["kind"]
    if kind in _EXTRA_ADAPTERS:
        return _EXTRA_ADAPTERS[kind](host)
    if kind == "github":
        return GitHubAdapter(
            base_url=host["base_url"],
            api_url=host["api_url"],
            sign_in_mode=host["sign_in_mode"],
            credentials=host.get("credentials") or {},
            service_token=host.get("service_token") or "",
            service_token_expires_at=host.get("service_token_expires_at") or "",
        )
    if kind == "gitlab":
        return GitLabAdapter(
            base_url=host["base_url"],
            api_url=host["api_url"],
            sign_in_mode=host["sign_in_mode"],
            credentials=host.get("credentials") or {},
            service_token=host.get("service_token") or "",
            service_token_expires_at=host.get("service_token_expires_at") or "",
        )
    if kind == "local":
        return LocalGitAdapter(root_dir=host["base_url"])
    raise ValueError(f"Unsupported host kind: {kind}")
