"""技能检索：只扫已发布版本，关键词打分（与记忆检索同一套 tokenizer）。"""

from __future__ import annotations

from typing import Any

from server.repositories import search_store

from .read import iso_ms, scan_published


def _entry(row: dict[str, Any]) -> dict[str, Any]:
    layer = str(row.get("layer") or "space")
    owner = str(row.get("ownerUserId") or "")
    return {
        "uri": f"{layer}/{owner + '/' if owner else ''}{row.get('name')}",
        "title": str(row.get("title") or ""),
        "tags": list(row.get("tags") or []),
        "body": f"{row.get('description') or ''}\n{row.get('content') or ''}",
        "updatedAt": iso_ms(row.get("updatedAt")),
        "updatedAtIso": row.get("updatedAt"),
        "name": row.get("name"),
        "layer": layer,
        "ownerUserId": row.get("ownerUserId"),
        "description": row.get("description"),
        "version": row.get("currentVersion"),
        "publishedAt": row.get("publishedAt"),
    }


def search_skills(space_dir: str, scopes: list[tuple[str, str | None]], *,
                  query: str, tags: list[str] | None = None,
                  limit: int = 8) -> dict[str, Any]:
    text = str(query or "").strip()
    if text == "":
        return {"ok": False, "message": "query 不能为空。"}
    tokens, phrase = search_store.tokenize(text)
    rows = [_entry(row) for row in scan_published(space_dir, scopes)]
    if isinstance(tags, list) and tags:
        wanted = {str(tag).lower() for tag in tags}
        rows = [row for row in rows
                if any(str(tag).lower() in wanted for tag in row.get("tags") or [])]
    if not rows:
        return {"ok": True, "results": [], "mode": "keyword", "total": 0}
    scored = [{"row": row, "keyword": search_store.keyword_score(row, tokens, phrase)}
              for row in rows]
    top = max((item["keyword"] for item in scored), default=0.0)
    results: list[dict[str, Any]] = []
    for item in sorted(scored, key=lambda entry: entry["keyword"], reverse=True):
        row = item["row"]
        score = 0.0 if top <= 0 else item["keyword"] / top
        results.append({
            "name": row["name"], "layer": row["layer"],
            "ownerUserId": row["ownerUserId"],
            "title": row["title"], "description": row["description"],
            "tags": row["tags"], "version": row["version"],
            "updatedAt": row["updatedAtIso"],
            "score": round(score, 3),
            "snippet": search_store.snippet_of(row, tokens, phrase),
        })
    return {"ok": True, "results": results[:max(1, int(limit))],
            "mode": "keyword", "total": len(rows)}
