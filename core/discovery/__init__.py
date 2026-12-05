"""AIVA Discovery Mode package — autonomous background research, knowledge curation, and retrieval."""

from core.discovery.config import DiscoveryConfig
from core.discovery.store import (
    BUILTIN_SEED_TOPICS,
    DiscoveryStore,
    VALID_ITEM_KINDS,
    VALID_ITEM_STATUSES,
    VALID_TOPIC_ORIGINS,
    compute_content_hash,
)

__all__ = [
    "DiscoveryConfig",
    "DiscoveryStore",
    "BUILTIN_SEED_TOPICS",
    "VALID_ITEM_KINDS",
    "VALID_ITEM_STATUSES",
    "VALID_TOPIC_ORIGINS",
    "compute_content_hash",
]
