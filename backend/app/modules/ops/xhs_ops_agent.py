from __future__ import annotations

import json
import re

from openai import OpenAI

from app.core.config import get_settings


class XhsOpsAgent:
    def __init__(self) -> None:
        self.settings = get_settings()

    def build_preview(
        self,
        message: str,
        llm_provider: str = "deepseek",
        product_name: str = "",
        product_info: str = "",
        shop_name: str = "",
        target_platform: str = "xiaohongshu",
    ) -> dict:
        product = product_name.strip() or self._extract_product_name(message, product_info) or "商品"
        info = product_info.strip()
        provider = (llm_provider or "").lower()
        warnings: list[str] = []
        generation_source = "fallback"
        model_used = ""

        tool_trace = [
            {"tool": "catalog_reader", "status": "done", "summary": f"识别商品主体：{product}"},
            {
                "tool": "audience_profiler",
                "status": "done",
                "summary": "已生成目标人群、使用场景和购买触发点",
            },
        ]

        plan = self._fallback_plan(product, info, shop_name, target_platform)
        try:
            if provider == "openai" and self.settings.openai_api_key:
                model_used = self.settings.openai_model
                plan = self._plan_with_llm(
                    message=message,
                    product_name=product,
                    product_info=info,
                    shop_name=shop_name,
                    target_platform=target_platform,
                    api_key=self.settings.openai_api_key,
                    base_url=self.settings.openai_base_url,
                    model=self.settings.openai_model,
                )
                generation_source = "llm"
            elif provider == "deepseek" and self.settings.deepseek_api_key:
                model_used = self.settings.deepseek_model
                plan = self._plan_with_llm(
                    message=message,
                    product_name=product,
                    product_info=info,
                    shop_name=shop_name,
                    target_platform=target_platform,
                    api_key=self.settings.deepseek_api_key,
                    base_url=self.settings.deepseek_base_url,
                    model=self.settings.deepseek_model,
                )
                generation_source = "llm"
            elif provider in {"openai", "deepseek"}:
                warnings.append(f"{provider} 未配置 API Key，已降级为模板生成。")
            else:
                warnings.append(f"不支持的 llm_provider: {provider}，已降级为模板生成。")
        except Exception as exc:
            warnings.append(f"LLM 生成失败，已降级为模板生成：{exc}")

        tool_trace.extend(
            [
                {"tool": "asset_prompt_builder", "status": "done", "summary": "已生成封面图/视频脚本提示词"},
                {"tool": "note_drafter", "status": "done", "summary": "已生成小红书标题、正文和标签草稿"},
                {"tool": "publish_workflow_planner", "status": "done", "summary": "已生成发布步骤与复核清单"},
            ]
        )

        return {
            "mode": "ops_preview_mvp",
            "generation_source": generation_source,
            "model_used": model_used,
            "warnings": warnings,
            "product_name": product,
            "shop_name": shop_name or "未填写店铺名",
            "target_platform": target_platform,
            "tool_trace": tool_trace,
            **plan,
        }

    def _plan_with_llm(
        self,
        message: str,
        product_name: str,
        product_info: str,
        shop_name: str,
        target_platform: str,
        api_key: str,
        base_url: str,
        model: str,
    ) -> dict:
        client = OpenAI(api_key=api_key, base_url=base_url)
        prompt = (
            "你是小红书运营Agent，请根据商品信息输出JSON，不要解释。\n"
            "字段："
            "{content_strategy:{target_audience,pain_points,selling_points,angles,search_queries},"
            "asset_plan:{image_search_queries,cover_prompt,video_prompt,shot_list},"
            "note_drafts:[{title,body,hashtags}],"
            "publish_playbook:{steps,checklist,next_actions}}\n"
            f"用户需求: {message}\n"
            f"商品名称: {product_name}\n"
            f"商品信息: {product_info or '无'}\n"
            f"店铺名: {shop_name or '无'}\n"
            f"平台: {target_platform}\n"
            "要求："
            "1. 面向小红书内容运营。"
            "2. 标题要口语化、种草感强。"
            "3. 视频提示词要适合图生视频/文生视频模型。"
            "4. 发布步骤要包含素材准备、封面、正文、标签、评论区互动。"
        )
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "只输出JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.6,
        )
        content = resp.choices[0].message.content or "{}"
        parsed = json.loads(self._extract_json(content))
        fallback = self._fallback_plan(product_name, product_info, shop_name, target_platform)
        return {
            "content_strategy": parsed.get("content_strategy", fallback["content_strategy"]),
            "asset_plan": parsed.get("asset_plan", fallback["asset_plan"]),
            "note_drafts": parsed.get("note_drafts", fallback["note_drafts"]),
            "publish_playbook": parsed.get("publish_playbook", fallback["publish_playbook"]),
        }

    def _fallback_plan(self, product_name: str, product_info: str, shop_name: str, target_platform: str) -> dict:
        product = product_name or "商品"
        descriptor = product_info or f"{product}，面向小红书用户做种草转化"
        target_audience = [
            f"近期想买{product}的人",
            f"正在做同类商品比较的人",
            f"关注颜值/实用性/性价比的消费人群",
        ]
        pain_points = [
            f"不知道{product}怎么选",
            f"担心踩坑，不知道值不值得买",
            f"想要真实体验、细节展示和购买建议",
        ]
        selling_points = [
            f"{product}的核心优势与使用场景",
            "颜值、材质、细节、容量/尺寸/做工",
            "适合送礼、自用、通勤或居家等使用场景",
        ]
        angles = [
            f"{product}真实上手体验",
            f"{product}选购避坑",
            f"{product}送礼/自用推荐",
        ]
        search_queries = [
            f"{product} 推荐",
            f"{product} 值得买吗",
            f"{product} 怎么选",
            f"{product} 开箱",
        ]
        cover_prompt = (
            f"为{product}生成小红书封面图，主体清晰居中，生活方式场景，柔和光线，"
            "白底或干净桌面背景，突出颜值与质感，适合种草风封面。"
        )
        video_prompt = (
            f"制作一条15秒小红书种草短视频，主题是{product}。"
            "镜头包含开箱、细节特写、手持展示、使用场景、重点卖点字幕、结尾购买引导，"
            "整体风格真实、明亮、生活化，适合女性向/通勤向种草内容。"
        )
        shot_list = [
            "镜头1：产品静物封面，3秒，突出整体颜值",
            "镜头2：开箱过程，2秒，增强期待感",
            "镜头3：细节特写，3秒，突出材质/工艺/配色",
            "镜头4：真实使用场景，4秒，突出实用价值",
            "镜头5：字幕总结卖点并引导互动，3秒",
        ]
        hashtags = [f"#{product}", "#好物推荐", "#小红书种草", "#购物分享", "#真实体验"]
        note_drafts = [
            {
                "title": f"{product}真的太会拿捏我了，想买的人先看这篇",
                "body": (
                    f"最近在认真研究{product}，先说结论：这类产品最容易踩坑的点其实不是价格，"
                    "而是颜值、做工和使用场景不匹配。\n\n"
                    f"我这次重点看了：{descriptor}。\n"
                    "如果你也在纠结要不要买、买哪款、值不值得入，可以重点看这几个点：\n"
                    "1. 真实使用场景适不适合你\n"
                    "2. 外观和细节是不是耐看\n"
                    "3. 性价比和使用体验能不能对上\n\n"
                    "如果你也在做同类选择，欢迎在评论区告诉我你的预算和需求，我可以继续帮你拆。"
                ),
                "hashtags": hashtags,
            },
            {
                "title": f"想买{product}的先别急，我把选购思路整理好了",
                "body": (
                    f"很多人买{product}都是先看颜值，但真正决定是否长期使用的，"
                    "往往是细节体验和适配场景。\n\n"
                    "这篇我想解决三个问题：\n"
                    f"- {product}适合什么人\n"
                    "- 选购时最容易忽略什么\n"
                    "- 怎么快速判断值不值得入\n\n"
                    "如果你后面想看我继续做开箱、对比、避坑版本，也可以直接留言。"
                ),
                "hashtags": hashtags,
            },
        ]
        publish_playbook = {
            "steps": [
                "读取商品信息和卖点，确认本次主推产品",
                "准备封面图/产品图/短视频素材",
                "根据视频提示词生成或整理素材",
                "从笔记草稿中选择一版标题与正文",
                f"进入{target_platform}发布页，上传素材并填写标题、正文、标签",
                "发布后在评论区主动回复高意向用户，收集后续需求",
            ],
            "checklist": [
                "标题不超过20字，突出痛点或结果",
                "首屏封面有明确产品主体",
                "正文前3行可独立吸引点击",
                "至少保留3-5个高相关标签",
                "评论区准备1条引导互动的话术",
            ],
            "next_actions": [
                "补充商品详情后，可继续生成更贴合的多版本文案",
                "补充图片/视频素材路径后，可继续接自动发布动作",
                "后续可加入竞品分析、热词参考和评论区自动回复",
            ],
        }
        return {
            "content_strategy": {
                "target_audience": target_audience,
                "pain_points": pain_points,
                "selling_points": selling_points,
                "angles": angles,
                "search_queries": search_queries,
            },
            "asset_plan": {
                "image_search_queries": [f"{product} 实拍", f"{product} 开箱", f"{product} 场景图"],
                "cover_prompt": cover_prompt,
                "video_prompt": video_prompt,
                "shot_list": shot_list,
            },
            "note_drafts": note_drafts,
            "publish_playbook": publish_playbook,
        }

    @staticmethod
    def _extract_product_name(message: str, product_info: str) -> str:
        text = f"{message} {product_info}".strip()
        patterns = [
            r"(?:出售|卖|主推|产品是|商品是)(.{2,20}?)(?:，|。|,|\\s)",
            r"(?:想要|想买|推广|宣传)(.{2,20}?)(?:，|。|,|\\s)",
            r"(.{2,20}?)(?:怎么运营|怎么推广|写笔记|发视频)",
        ]
        for pattern in patterns:
            m = re.search(pattern, text)
            if m:
                return re.sub(r"[的客户客户群体用户人群]", "", m.group(1)).strip()
        return ""

    @staticmethod
    def _extract_json(content: str) -> str:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end == -1:
            return "{}"
        return content[start : end + 1]
