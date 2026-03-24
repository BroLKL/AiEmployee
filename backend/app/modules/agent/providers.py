from __future__ import annotations

import json

from openai import OpenAI

from app.core.config import get_settings


class LLMProvider:
    def decide(self, prompt: str) -> dict:
        raise NotImplementedError


class RuleBasedProvider(LLMProvider):
    def decide(self, prompt: str) -> dict:
        lower = prompt.lower()
        if "评论" in prompt or "comment" in lower:
            return {"action": "swipe", "reason": "滚动评论区采集更多线索", "x": 500, "y": 1400, "x2": 500, "y2": 600}
        return {"action": "tap", "reason": "尝试进入可操作区域", "x": 500, "y": 380}


class OpenAIProvider(LLMProvider):
    def __init__(self) -> None:
        settings = get_settings()
        self.model = settings.openai_model
        self.client = OpenAI(api_key=settings.openai_api_key, base_url=settings.openai_base_url)

    def decide(self, prompt: str) -> dict:
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": "你是Android自动化代理，只输出JSON动作对象。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
        content = resp.choices[0].message.content or "{}"
        return json.loads(self._extract_json(content))

    @staticmethod
    def _extract_json(content: str) -> str:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end == -1:
            return "{}"
        return content[start : end + 1]


class DeepSeekProvider(LLMProvider):
    def __init__(self) -> None:
        settings = get_settings()
        self.model = settings.deepseek_model
        self.client = OpenAI(api_key=settings.deepseek_api_key, base_url=settings.deepseek_base_url)

    def decide(self, prompt: str) -> dict:
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": "你是Android自动化代理，只输出JSON动作对象。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
        content = resp.choices[0].message.content or "{}"
        return json.loads(self._extract_json(content))

    @staticmethod
    def _extract_json(content: str) -> str:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end == -1:
            return "{}"
        return content[start : end + 1]


def build_provider(name: str) -> LLMProvider:
    normalized = (name or "").lower()
    settings = get_settings()
    if normalized == "openai" and settings.openai_api_key:
        return OpenAIProvider()
    if normalized == "deepseek" and settings.deepseek_api_key:
        return DeepSeekProvider()
    return RuleBasedProvider()
