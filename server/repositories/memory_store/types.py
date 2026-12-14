"""记忆条目类型与目录映射常量。"""

from __future__ import annotations


LAYER_SELF = "self"


LAYER_SPACE = "space"


TYPE_DIRS = {
    "preference": "memories/preferences",
    "entity": "memories/entities",
    "event": "memories/events",
    "experience": "memories/experiences",
    "note": "resources/notes",
    "resource": "resources/notes",
    "wiki": "resources/wiki",
    "decision": "decisions",
}


SCAN_SUBDIRS = [
    "memories/preferences",
    "memories/entities",
    "memories/events",
    "memories/experiences",
    "resources",
    "decisions",
]


WRITABLE_TYPES = ["preference", "entity", "event", "experience", "note", "resource", "wiki"]


MEMORY_TYPES = [*WRITABLE_TYPES, "decision"]


UNPUBLISHED_STATUS = ("draft", "pending", "rejected")


EXTRA_META_KEYS = (
    "copiedFrom", "sharedBy", "sharedBy", "sharedAt", "originUpdated",
    "derived", "sources", "distilledAt", "model", "confidence",
    "reviewStatus", "reviewedBy", "reviewedAt", "autoPublished", "publishedAt",
    "rulesVersion", "rejectedReason", "layer",
    "server", "pwd", "projectId",
)
