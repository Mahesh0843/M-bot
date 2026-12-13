"""Provider-agnostic data models used by handlers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SearchResult:
    id: str
    title: str


@dataclass(frozen=True)
class Link:
    quality: str
    url: str
