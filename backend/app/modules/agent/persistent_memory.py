from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.config import get_settings


class PersistentMemory:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.path = self.settings.runtime_dir / "agent_memory.json"
        self._ensure_file()

    def _ensure_file(self) -> None:
        if self.path.exists():
            payload = self.load()
            self.save(payload)
            return
        self.save(self._default_payload())

    @staticmethod
    def _default_payload() -> dict[str, Any]:
        return {
            "user_profile": {},
            "shop_profile": {},
            "preferences": {},
            "long_term_notes": [],
            "experience_notes": [],
            "episode_summaries": [],
            "installed_tools": [],
            "updated_at": datetime.utcnow().isoformat() + "Z",
        }

    def _normalize_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        normalized = self._default_payload()
        normalized["user_profile"] = payload.get("user_profile", {})
        normalized["shop_profile"] = payload.get("shop_profile", {})
        normalized["preferences"] = payload.get("preferences", payload.get("preferences", {}))
        normalized["installed_tools"] = payload.get("installed_tools", [])
        normalized["episode_summaries"] = payload.get("episode_summaries", [])

        # 兼容旧 notes 结构
        legacy_notes = payload.get("notes", [])
        normalized["long_term_notes"] = payload.get("long_term_notes", [])
        normalized["experience_notes"] = payload.get("experience_notes", [])
        if legacy_notes:
            for note in legacy_notes:
                if "经验" in "".join(note.get("tags", [])):
                    normalized["experience_notes"].append(note)
                else:
                    normalized["long_term_notes"].append(note)
        normalized["updated_at"] = payload.get("updated_at", normalized["updated_at"])
        return normalized

    def load(self) -> dict[str, Any]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else self._default_payload()
            return self._normalize_payload(payload)
        except Exception:
            return self._default_payload()

    def save(self, payload: dict[str, Any]) -> None:
        normalized = self._normalize_payload(payload)
        normalized["updated_at"] = datetime.utcnow().isoformat() + "Z"
        self.path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _trim_items(items: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
        if len(items) <= limit:
            return items
        return items[-limit:]

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        cleaned = "".join(ch.lower() if ch.isalnum() else " " for ch in text)
        return {item for item in cleaned.split() if len(item) >= 2}

    @classmethod
    def _score_item(cls, query: str, text: str, tags: list[str] | None = None) -> int:
        if not query.strip():
            return 0
        query_tokens = cls._tokenize(query)
        item_tokens = cls._tokenize(text + " " + " ".join(tags or []))
        score = len(query_tokens.intersection(item_tokens))
        lowered_query = query.lower().strip()
        lowered_text = text.lower()
        if lowered_query and lowered_query in lowered_text:
            score += 8
        for tag in tags or []:
            if lowered_query and lowered_query in str(tag).lower():
                score += 3
        return score

    def summary(self) -> dict[str, Any]:
        payload = self.load()
        latest_notes = (payload.get("long_term_notes", []) + payload.get("experience_notes", []))[-8:]
        episodes = payload.get("episode_summaries", [])
        return {
            "path": str(self.path),
            "notes_count": len(payload.get("long_term_notes", [])) + len(payload.get("experience_notes", [])),
            "episode_summaries_count": len(episodes),
            "installed_tools_count": len(payload.get("installed_tools", [])),
            "latest_notes": latest_notes,
            "latest_episodes": episodes[-5:] if isinstance(episodes, list) else [],
            "user_profile": payload.get("user_profile", {}),
            "shop_profile": payload.get("shop_profile", {}),
            "preferences": payload.get("preferences", {}),
            "updated_at": payload.get("updated_at", ""),
        }

    def recall(self, query: str = "", target_app: str = "", max_notes: int = 6, max_episodes: int = 4) -> dict[str, Any]:
        payload = self.load()
        notes = list(payload.get("long_term_notes", [])) + list(payload.get("experience_notes", []))
        ranked_notes = sorted(
            notes,
            key=lambda item: self._score_item(
                query,
                str(item.get("content", "")),
                [str(tag) for tag in item.get("tags", []) if isinstance(tag, str)],
            ),
            reverse=True,
        )
        relevant_notes = [item for item in ranked_notes if self._score_item(query, str(item.get("content", "")), item.get("tags", [])) > 0]
        if not relevant_notes:
            relevant_notes = notes[-max_notes:]

        episodes = list(payload.get("episode_summaries", []))
        ranked_episodes = sorted(
            episodes,
            key=lambda item: self._score_item(
                query,
                " ".join(
                    [
                        str(item.get("summary", "")),
                        str(item.get("goal", "")),
                        str(item.get("product_name", "")),
                        str(item.get("shop_name", "")),
                    ]
                ),
                [str(tag) for tag in item.get("tags", []) if isinstance(tag, str)],
            ),
            reverse=True,
        )
        relevant_episodes = [
            item
            for item in ranked_episodes
            if self._score_item(
                query,
                " ".join(
                    [
                        str(item.get("summary", "")),
                        str(item.get("goal", "")),
                        str(item.get("product_name", "")),
                        str(item.get("shop_name", "")),
                    ]
                ),
                item.get("tags", []),
            )
            > 0
        ]
        if not relevant_episodes:
            relevant_episodes = episodes[-max_episodes:]

        return {
            "path": str(self.path),
            "query": query,
            "target_app": target_app,
            "user_profile": payload.get("user_profile", {}),
            "shop_profile": payload.get("shop_profile", {}),
            "preferences": payload.get("preferences", {}),
            "relevant_notes": relevant_notes[:max_notes],
            "relevant_episodes": relevant_episodes[:max_episodes],
            "installed_tools": self._trim_items(list(payload.get("installed_tools", [])), 5),
            "updated_at": payload.get("updated_at", ""),
        }

    def remember(
        self,
        *,
        category: str,
        content: str = "",
        key: str = "",
        value: Any = None,
        tags: list[str] | None = None,
        source: str = "agent",
    ) -> dict[str, Any]:
        if category in {"user_profile", "shop_profile", "preferences"} and key:
            return {
                "status": "done",
                "type": "profile",
                "profile_update": self.set_profile(category, key, value if value is not None else content),
            }
        note_category = category if category in {"long_term_notes", "experience_notes"} else "long_term_notes"
        note = self.add_note(content=content, tags=tags, source=source, category=note_category)
        return {"status": "done", "type": "note", "note": note}

    def add_note(
        self,
        content: str,
        tags: list[str] | None = None,
        source: str = "agent",
        category: str = "long_term_notes",
    ) -> dict[str, Any]:
        payload = self.load()
        category = category if category in {"long_term_notes", "experience_notes"} else "long_term_notes"
        clean_content = content.strip()
        bucket = payload.setdefault(category, [])
        for item in reversed(bucket):
            if str(item.get("content", "")).strip() == clean_content:
                return item
        note = {
            "id": f"mem-{int(datetime.utcnow().timestamp() * 1000)}",
            "content": clean_content,
            "tags": tags or [],
            "source": source,
            "created_at": datetime.utcnow().isoformat() + "Z",
        }
        bucket.append(note)
        payload[category] = self._trim_items(bucket, 200)
        self.save(payload)
        return note

    def set_profile(self, bucket: str, key: str, value: Any) -> dict[str, Any]:
        payload = self.load()
        if bucket not in {"user_profile", "shop_profile", "preferences"}:
            bucket = "preferences"
        payload.setdefault(bucket, {})[key] = value
        self.save(payload)
        return {"bucket": bucket, "key": key, "value": value}

    def record_tool_install(self, tool_name: str, manager: str, result: dict[str, Any]) -> dict[str, Any]:
        payload = self.load()
        item = {
            "tool_name": tool_name,
            "manager": manager,
            "status": result.get("status", "unknown"),
            "version_hint": result.get("version_hint", ""),
            "verified": result.get("verified", False),
            "verify_message": result.get("verify_message", ""),
            "message": result.get("message", ""),
            "created_at": datetime.utcnow().isoformat() + "Z",
        }
        installs = payload.setdefault("installed_tools", [])
        installs.append(item)
        payload["installed_tools"] = self._trim_items(installs, 100)
        self.save(payload)
        return item

    def add_episode_summary(
        self,
        summary: str,
        *,
        goal: str = "",
        product_name: str = "",
        shop_name: str = "",
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        payload = self.load()
        episode = {
            "id": f"ep-{int(datetime.utcnow().timestamp() * 1000)}",
            "summary": summary.strip(),
            "goal": goal,
            "product_name": product_name,
            "shop_name": shop_name,
            "tags": tags or [],
            "created_at": datetime.utcnow().isoformat() + "Z",
        }
        payload.setdefault("episode_summaries", []).append(episode)
        # 控制体积：仅保留最近 50 条摘要
        summaries = payload.get("episode_summaries", [])
        if isinstance(summaries, list) and len(summaries) > 50:
            payload["episode_summaries"] = summaries[-50:]
        self.save(payload)
        return episode
