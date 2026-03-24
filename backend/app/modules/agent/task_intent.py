from __future__ import annotations

import json
import re
from typing import Any

from openai import OpenAI

from app.core.config import get_settings


def parse_task_intent(message: str, llm_provider: str) -> dict:
    settings = get_settings()
    text = (message or "").strip()
    if not text:
        return _fallback_intent("销售线索挖掘")
    # 关键槽位（搜索词/目标数量/联系方式要求）由规则稳定提取，避免LLM漂移
    slots = _extract_slots(text)
    fallback = _fallback_intent(text)
    fallback["keyword"] = slots["product_keyword"]
    fallback["search_term"] = slots["product_keyword"]
    fallback["target_leads"] = slots["target_leads"]
    fallback["require_contact"] = slots["require_contact"]

    provider = llm_provider.lower()
    try:
        if provider == "openai" and settings.openai_api_key:
            parsed = _parse_with_llm(
                text=text,
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
                model=settings.openai_model,
            )
            return _merge_with_fallback(parsed, fallback)
        if provider == "deepseek" and settings.deepseek_api_key:
            parsed = _parse_with_llm(
                text=text,
                api_key=settings.deepseek_api_key,
                base_url=settings.deepseek_base_url,
                model=settings.deepseek_model,
            )
            return _merge_with_fallback(parsed, fallback)
    except Exception:
        pass
    return fallback


def _parse_with_llm(text: str, api_key: str, base_url: str, model: str) -> dict:
    client = OpenAI(api_key=api_key, base_url=base_url)
    prompt = (
        "你是任务理解器。把用户需求解析成JSON并且只输出JSON。\n"
        "字段: {goal, product_keyword, target_leads, require_contact, target_audience, app_hint, confidence, summary}\n"
        "要求:\n"
        "1) product_keyword 必须是商品核心词，不包含数量、客户、感兴趣、联系方式、报告等词。\n"
        "2) target_leads 是数字。\n"
        "3) require_contact 是布尔值。\n"
        "4) 只返回JSON，不要解释。\n"
        f"用户输入: {text}"
    )
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "只返回JSON，不要解释。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
    )
    content = resp.choices[0].message.content or "{}"
    parsed = json.loads(_extract_json(content))
    llm_keyword = str(parsed.get("product_keyword", parsed.get("keyword", text)))
    keyword = _clean_core_product_term(llm_keyword)
    if not _looks_reasonable_keyword(keyword) or _contains_business_noise(keyword):
        keyword = fallback_keyword = _extract_keyword(text)
    else:
        fallback_keyword = _extract_keyword(text)
        # 如果LLM结果比规则结果更脏，退回规则
        if _contains_business_noise(keyword) or len(keyword) < 2:
            keyword = fallback_keyword

    summary = str(parsed.get("summary", f"为你寻找{keyword}相关客户线索"))
    if not _looks_readable_chinese(summary):
        summary = f"为你寻找{keyword}相关客户线索"

    search_term = keyword

    return {
        "goal": str(parsed.get("goal", "销售线索挖掘")),
        "keyword": keyword,
        "search_term": search_term,
        "target_audience": str(parsed.get("target_audience", "")),
        "app_hint": str(parsed.get("app_hint", "xiaohongshu_web")),
        "require_contact": bool(parsed.get("require_contact", _detect_require_contact(text))),
        "target_leads": _detect_target_leads(text, parsed.get("target_leads")),
        "confidence": _safe_confidence(parsed.get("confidence", 0.8)),
        "summary": summary,
    }


def _fallback_intent(text: str) -> dict:
    slots = _extract_slots(text)
    keyword = slots["product_keyword"]
    require_contact = slots["require_contact"]
    return {
        "goal": "销售线索挖掘",
        "keyword": keyword,
        "search_term": keyword,
        "target_audience": f"{keyword}相关潜在客户",
        "app_hint": "xiaohongshu_web",
        "require_contact": require_contact,
        "target_leads": slots["target_leads"],
        "confidence": 0.45,
        "summary": f"为你寻找{keyword}相关客户线索" + ("（优先联系方式）" if require_contact else ""),
    }


def _extract_keyword(text: str) -> str:
    cleaned = _remove_instruction_noise(text)
    patterns = [
        r"(?:需要)(.{2,30}?)(?:的?(?:客户|潜在客户|用户|买家))",
        r"(?:找|寻找|挖掘|筛选)(?:一下|一批|一些|下)?(.{2,30}?)(?:的?(?:客户|潜在客户|用户|买家))",
        r"(?:对)(.{2,30}?)(?:感兴趣)(?:的?(?:客户|潜在客户|用户|买家))",
        r"(.{2,30}?)(?:的?(?:客户|潜在客户|用户|买家))",
    ]
    for pattern in patterns:
        match = re.search(pattern, cleaned)
        if match:
            candidate = _clean_core_product_term(match.group(1))
            if _looks_reasonable_keyword(candidate) and not _contains_business_noise(candidate):
                return candidate
    candidate = _clean_core_product_term(cleaned)
    if _looks_reasonable_keyword(candidate) and not _contains_business_noise(candidate):
        return candidate
    return "销售线索"


def _extract_slots(text: str) -> dict[str, Any]:
    product = _extract_product_keyword(text)
    return {
        "product_keyword": product if product else "销售线索",
        "target_leads": _detect_target_leads(text, None),
        "require_contact": _detect_require_contact(text),
    }


def _extract_product_keyword(text: str) -> str:
    source = _remove_instruction_noise(text)
    source = source.replace("，", ",").replace("。", ",").replace("；", ",").replace("：", ",")
    # 去掉“给我找3个/收集3个”等数量性指令片段
    source = re.sub(r"(给我)?找[一二三四五六七八九十两\d]+(个|位)", "", source)
    source = re.sub(r"收集[一二三四五六七八九十两\d]+(个|位)", "", source)

    # 优先：围绕客户/买家短语提取
    patterns = [
        r"(?:需要|寻找|找|筛选|挖掘)?(?:一下|一批|一些|下)?(.{2,40}?)(?:的?(?:客户|潜在客户|买家|用户))",
        r"(?:有意购买|想买|打算购买|对)(.{2,40}?)(?:感兴趣)?",
    ]
    candidates: list[str] = []
    for p in patterns:
        for m in re.finditer(p, source):
            candidates.append(m.group(1))

    # 再兜底：取整句
    if not candidates:
        candidates = [source]

    for c in candidates:
        cleaned = _clean_core_product_term(c)
        if _looks_reasonable_keyword(cleaned) and not _contains_business_noise(cleaned):
            return cleaned

    return ""


def _normalize_keyword(keyword: str) -> str:
    # 仅保留中英文和数字，避免模型异常输出乱码/提示词污染关键词
    value = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", keyword)
    return value[:24] if value else "销售线索"


def _extract_json(content: str) -> str:
    start = content.find("{")
    end = content.rfind("}")
    if start == -1 or end == -1:
        return "{}"
    return content[start : end + 1]


def _looks_reasonable_keyword(keyword: str) -> bool:
    if not keyword or len(keyword) < 2:
        return False
    # 防止模型异常输出一整段乱码或提示词
    bad_tokens = ["json", "输出", "assistant", "role", "```"]
    lower = keyword.lower()
    if any(t in lower for t in bad_tokens):
        return False
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z0-9]{2,}", keyword))


def _looks_readable_chinese(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]{4,}", text))


def _safe_confidence(value: object) -> float:
    try:
        num = float(value)
    except Exception:
        return 0.7
    return min(1.0, max(0.0, num))


def _merge_with_fallback(parsed: dict, fallback: dict) -> dict:
    # 关键槽位统一用规则结果，LLM仅补充文本说明类字段
    merged = dict(parsed)

    merged["keyword"] = str(fallback.get("keyword", "销售线索"))
    merged["search_term"] = str(fallback.get("search_term", merged["keyword"]))
    merged["target_leads"] = int(fallback.get("target_leads", 3))
    merged["require_contact"] = bool(fallback.get("require_contact", False))
    merged["app_hint"] = "xiaohongshu_web"

    if not _looks_readable_chinese(str(merged.get("summary", ""))):
        merged["summary"] = fallback.get("summary", "")
    if not _looks_readable_chinese(str(merged.get("goal", ""))):
        merged["goal"] = fallback.get("goal", "销售线索挖掘")
    if not _looks_readable_chinese(str(merged.get("target_audience", ""))):
        merged["target_audience"] = fallback.get("target_audience", "")
    merged["confidence"] = _safe_confidence(merged.get("confidence", 0.7))
    return merged


def _remove_instruction_noise(text: str) -> str:
    value = text
    noise_patterns = [
        r"我希望你帮我",
        r"帮我",
        r"请你",
        r"请",
        r"整理为报告给我",
        r"整理成报告给我",
        r"整理为报告",
        r"给我报告",
        r"并输出报告",
        r"我希望你",
        r"希望你",
        r"帮我找一下",
    ]
    for p in noise_patterns:
        value = re.sub(p, "", value)
    return value.strip()


def _remove_tail_noise(text: str) -> str:
    value = text
    tail_patterns = [
        r"(?:购买)?客户.*$",
        r"潜在客户.*$",
        r"的评论.*$",
        r"评论.*$",
        r"联系方式.*$",
        r"客户信息.*$",
        r"客户资料.*$",
    ]
    for p in tail_patterns:
        value = re.sub(p, "", value)
    return value.strip()


def _clean_core_product_term(text: str) -> str:
    value = _remove_tail_noise(text)
    # 去掉前缀动词，但不能吞掉后面的核心商品词
    value = re.sub(
        r"^((我需要|需要|帮我找|帮我寻找|请帮我找|请帮我寻找|寻找|找|筛选|挖掘|对|想买|想要|有意购买|想要一个|想要个|求推荐|求购)"
        r"|买"
        r"|([一二三四五六七八九十两\d]+(位|个)))+",
        "",
        value,
    ).strip()
    # 去掉末尾任务描述词，不影响中间的商品词
    value = re.sub(r"(联系方式|电话|微信|私信|报告|客户信息|线索收集)$", "", value).strip()
    value = value.strip()
    value = _normalize_keyword(value)
    value = _remove_business_noise_tokens(value)
    # 排除纯数字（例如把“3个客户”误当关键词）
    if re.fullmatch(r"\d+", value or ""):
        return ""
    return value


def _contains_business_noise(value: str) -> bool:
    if re.search(r"[一二三四五六七八九十两\d]+位", value):
        return True
    if re.search(r"[一二三四五六七八九十两\d]+个", value):
        return True
    noise_tokens = [
        "客户",
        "潜在",
        "感兴趣",
        "有意购买",
        "购买",
        "联系方式",
        "报告",
        "线索",
        "位",
        "个",
    ]
    return any(token in value for token in noise_tokens)


def _remove_business_noise_tokens(value: str) -> str:
    patterns = [
        r"(潜在)?客户",
        r"感兴趣",
        r"有意购买",
        r"购买",
        r"寻找",
        r"筛选",
        r"挖掘",
        r"意向",
        r"联系方式",
        r"线索",
        r"报告",
        r"收集",
        r"整理",
        r"给我找",
        r"给我",
        r"需要",
        r"寻找",
        r"寻",
        r"找一下",
        r"找",
        r"想要一个",
        r"想要个",
        r"想要",
        r"想买",
        r"求推荐",
        r"求购",
        r"买",
        r"[一二三四五六七八九十两\d]+位",
        r"[一二三四五六七八九十两\d]+个",
    ]
    result = value
    for p in patterns:
        result = re.sub(p, "", result)
    return result.strip()


def _detect_require_contact(text: str) -> bool:
    markers = ["联系方式", "微信", "电话", "vx", "v信", "联系我", "私信我", "留个联系方式"]
    lowered = text.lower()
    return any(m.lower() in lowered for m in markers)


def _detect_target_leads(text: str, from_model: object) -> int:
    if from_model is not None:
        try:
            value = int(from_model)
            return min(20, max(1, value))
        except Exception:
            pass
    m = re.search(r"(收集|筛选|找到|找)(\d{1,2})个", text)
    if m:
        return min(20, max(1, int(m.group(2))))
    m2 = re.search(r"(\d{1,2})位", text)
    if m2:
        return min(20, max(1, int(m2.group(1))))
    return 3
