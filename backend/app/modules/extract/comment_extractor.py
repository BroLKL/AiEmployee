from __future__ import annotations

import re

from app.core.models import ScreenObservation


class CommentExtractor:
    COMMENT_PATTERN = re.compile(r"^\s*([^:：]{1,20})[:：]\s*(.+)$")

    def extract(self, observation: ScreenObservation) -> list[dict]:
        rows: list[dict] = []
        for line in observation.ocr_lines:
            m = self.COMMENT_PATTERN.match(line)
            if not m:
                continue
            username = m.group(1).strip()
            content = m.group(2).strip()
            if not content:
                continue
            rows.append(
                {
                    "username": username,
                    "content": content,
                    "timestamp": "",
                    "likes": None,
                    "source": "comment_list",
                }
            )
        return rows

    def dedupe(self, rows: list[dict]) -> list[dict]:
        seen: set[str] = set()
        result: list[dict] = []
        for row in rows:
            key = f"{row.get('username')}|{row.get('content')}"
            if key in seen:
                continue
            seen.add(key)
            result.append(row)
        return result
