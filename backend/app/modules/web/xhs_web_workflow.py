from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path

from openai import OpenAI

from app.core.config import get_settings
from app.core.models import TaskRecord
from app.core.store import store


class XhsWebWorkflow:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.profile_dir = self.settings.runtime_dir / "browser_profile" / "xhs"
        self.profile_dir.mkdir(parents=True, exist_ok=True)

    def run(self, task: TaskRecord) -> dict:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "缺少 playwright 依赖，请先安装 requirements.txt。"
            ) from exc

        keyword = self._safe_keyword(task.request.keyword or "销售线索")
        search_term = self._safe_keyword(task.request.search_term or keyword)
        comments: list[dict] = []
        leads: list[dict] = []
        with sync_playwright() as p:
            context = None
            try:
                context = p.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile_dir),
                    headless=False,
                    channel="chrome",
                    viewport={"width": 1440, "height": 900},
                )
            except Exception:
                # 如果系统没有Chrome渠道，回退到内置浏览器（首次可能需 playwright install chromium）
                context = p.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile_dir),
                    headless=False,
                    viewport={"width": 1440, "height": 900},
                )

            page = context.pages[0] if context.pages else context.new_page()
            self._event(task.id, "info", "阶段1/5：已启动浏览器，准备进入小红书网页版")
            page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded")
            self._capture_stage(task.id, page, "01_home")
            self._wait_login_or_reuse(task.id, page, timeout_seconds=120)

            self._event(task.id, "info", "阶段2/5：进入搜索页并执行关键词搜索")
            self._search_keyword(page, search_term)
            search_result_url = page.url
            self._capture_stage(task.id, page, "02_search")
            self._event(task.id, "info", f"已执行搜索词: {search_term}（客户筛选关键词: {keyword}）")

            self._event(task.id, "info", "阶段3/5：仅通过结果页点击笔记并采集，直到满足目标潜客数量")
            opened_note_ids: set[str] = set()
            note_index = 0
            for batch in range(10):
                if len(leads) >= task.request.target_leads:
                    break
                links = self._collect_result_links(task.id, page)
                if not links:
                    self._event(task.id, "info", f"结果页第{batch+1}轮未发现可点击笔记，尝试下滑后继续")
                    page.mouse.wheel(0, 1500)
                    page.wait_for_timeout(1200)
                    continue
                for link in links:
                    if len(leads) >= task.request.target_leads:
                        break
                    note_id = self._extract_note_id(link)
                    if note_id and note_id in opened_note_ids:
                        continue
                    note_index += 1
                    opened = False
                    try:
                        # 强制只走结果页点击路径，不再直链跳转
                        page = self._open_note_from_results(page=page, context=context, note_link=link)
                        opened = True
                    except Exception:
                        opened = False
                    if not opened:
                        self._event(task.id, "info", f"第{note_index}个候选结果页点击失败，已跳过")
                        continue
                    if note_id:
                        opened_note_ids.add(note_id)
                    self._event(task.id, "info", f"已从结果页点击打开第{note_index}个帖子: {link}")
                    if self._is_unavailable_note(page):
                        self._event(task.id, "info", f"第{note_index}个帖子不可浏览（需App打开或受限），已跳过")
                        page = self._return_to_search_results(page, search_result_url, search_term)
                        continue
                    if task.request.exclude_ads and self._is_ad_note(page):
                        self._event(task.id, "info", f"第{note_index}个帖子识别为广告，已跳过")
                        page = self._return_to_search_results(page, search_result_url, search_term)
                        continue

                    self._capture_stage(task.id, page, f"03_note_{note_index}")
                    self._focus_comments_panel(page)
                    rounds = 3
                    for idx in range(rounds):
                        if self._is_unavailable_note(page):
                            self._event(task.id, "info", f"帖子{note_index} 采集中检测为不可浏览，切换下一个帖子")
                            break
                        extracted = self._sanitize_comment_candidates(self._extract_comment_candidates(page), keyword)
                        comments.extend(extracted)
                        round_leads = self._score_leads(
                            extracted,
                            keyword,
                            require_contact=task.request.require_contact,
                            customer_intent_required=task.request.customer_intent_required,
                        )
                        leads.extend(round_leads)
                        self._event(
                            task.id,
                            "collect",
                            (
                                f"[V2] 帖子{note_index} 第{idx+1}轮：评论候选 {len(extracted)} 条，"
                                f"本轮潜客 {len(round_leads)} 条，累计潜客 {len(self._dedupe_leads(leads))} 条"
                            ),
                        )
                        self._scroll_for_comments(page)
                        time.sleep(1.0)

                        if len(self._dedupe_leads(leads)) >= task.request.target_leads:
                            break
                        # 连续空潜客时提前切下一个帖子，避免在无效帖上耗尽轮次
                        if idx >= 1 and len(round_leads) == 0 and len(extracted) < 8:
                            self._event(task.id, "info", f"帖子{note_index} 潜客信号弱，提前切换下一个帖子")
                            break
                    if len(leads) < task.request.target_leads:
                        page = self._return_to_search_results(page, search_result_url, search_term)
                page.mouse.wheel(0, 1200)
                page.wait_for_timeout(800)

            context.close()

        deduped_comments = self._sanitize_comment_candidates(self._dedupe(comments), keyword)
        deduped_leads = self._score_leads(
            deduped_comments,
            keyword,
            require_contact=task.request.require_contact,
            customer_intent_required=task.request.customer_intent_required,
        )
        deduped_leads = self._refine_leads_with_llm(task, deduped_comments, deduped_leads, keyword)
        if len(deduped_leads) < task.request.target_leads:
            self._event(
                task.id,
                "info",
                f"候选帖子已遍历，仍未达标（目标{task.request.target_leads}，当前{len(deduped_leads)}）",
            )
        self._event(task.id, "info", f"阶段5/5：采集完成，评论 {len(deduped_comments)} 条，潜客 {len(deduped_leads)} 条")
        return {
            "comments": deduped_comments,
            "leads": deduped_leads,
            "assistant_message": self._build_assistant_message(deduped_leads, task.request.target_leads),
        }

    def _collect_result_links(self, task_id: str, page) -> list[str]:
        links: list[str] = []
        seen: set[str] = set()
        try:
            batch_links = page.evaluate(
                """
                () => Array.from(document.querySelectorAll('a[href*="/explore/"]'))
                  .map(a => a.href)
                  .filter(Boolean)
                """
            )
        except Exception:
            batch_links = []
        for link in batch_links:
            normalized = str(link).split("?")[0]
            if normalized in seen:
                continue
            seen.add(normalized)
            links.append(str(link))
        self._event(task_id, "info", f"当前结果页可点击候选: {len(links)}")
        return links

    def _open_note_from_results(self, page, context, note_link: str):
        note_id = self._extract_note_id(note_link)
        if not note_id:
            raise RuntimeError("无法识别帖子ID")
        selectors = [
            f"a[href*='/explore/{note_id}']",
            f"a[href*='{note_id}']",
        ]
        before_url = page.url
        # 先尝试JS精确点击，避免locator可见性和层级问题
        try:
            clicked = page.evaluate(
                """
                (noteId) => {
                  const anchors = Array.from(document.querySelectorAll("a[href*='/explore/']"));
                  const target = anchors.find((a) => {
                    const href = (a.getAttribute("href") || "") + " " + (a.href || "");
                    return href.includes(noteId);
                  });
                  if (!target) return false;
                  target.scrollIntoView({ behavior: "instant", block: "center" });
                  const clickable = target.closest("section, article, div") || target;
                  clickable.click();
                  return true;
                }
                """,
                note_id,
            )
            if clicked:
                page.wait_for_timeout(1800)
                if self._is_note_opened(page, before_url):
                    return page
        except Exception:
            pass

        for selector in selectors:
            try:
                locator = page.locator(selector)
                count = locator.count()
                if count <= 0:
                    continue
                for i in range(min(3, count)):
                    candidate = locator.nth(i)
                    if not candidate.is_visible():
                        continue
                    next_page = self._click_and_wait_navigation_or_popup(context, page, candidate)
                    next_page.wait_for_timeout(1200)
                    if self._is_note_opened(next_page, before_url):
                        return next_page
            except Exception:
                continue
        raise RuntimeError("结果页点击进入帖子失败")

    def _return_to_search_results(self, page, search_result_url: str, search_term: str):
        try:
            page.go_back(timeout=3500)
            page.wait_for_timeout(1200)
            # 返回后存在搜索输入框，认为已回到结果页
            if page.locator("input[placeholder*='搜索']").count() > 0:
                return page
        except Exception:
            pass
        try:
            page.goto(search_result_url, wait_until="domcontentloaded")
            page.wait_for_timeout(1200)
            if page.locator("a[href*='/explore/']").count() > 0:
                return page
        except Exception:
            pass
        page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded")
        page.wait_for_timeout(1000)
        self._search_keyword(page, search_term)
        return page

    @staticmethod
    def _extract_note_id(link: str) -> str:
        m = re.search(r"/explore/([^/?#]+)", link or "")
        return m.group(1) if m else ""

    def _focus_comments_panel(self, page) -> None:
        selectors = [
            "text=评论",
            "[class*='comment']",
            "[class*='Comment']",
            "button:has-text('评论')",
        ]
        for selector in selectors:
            try:
                locator = page.locator(selector)
                if locator.count() > 0 and locator.first.is_visible():
                    locator.first.click(timeout=700)
                    page.wait_for_timeout(500)
                    return
            except Exception:
                continue

    def _wait_login_or_reuse(self, task_id: str, page, timeout_seconds: int) -> None:
        deadline = time.time() + timeout_seconds
        self._event(task_id, "info", "检测登录状态中（首次运行请手动登录，后续会自动复用）")
        has_prompted_login = False
        login_hints = [
            "text=登录",
            "text=手机号登录",
            "text=验证码登录",
            "[class*='login']",
        ]
        search_selectors = [
            "input[placeholder*='搜索']",
            "input[type='search']",
            "input",
        ]
        while time.time() < deadline:
            need_login = False
            for hint in login_hints:
                try:
                    if page.locator(hint).count() > 0:
                        need_login = True
                        break
                except Exception:
                    continue

            for selector in search_selectors:
                try:
                    if page.locator(selector).count() > 0 and not need_login:
                        self._event(task_id, "info", "登录态已可用，进入自动执行")
                        return
                except Exception:
                    continue
            if need_login and not has_prompted_login:
                self._event(task_id, "info", "请在120秒内手动完成登录（仅首次），完成后任务将自动继续")
                has_prompted_login = True
            time.sleep(1)
        raise RuntimeError("未检测到搜索框，请确认小红书页面已正常打开并完成登录")

    def _search_keyword(self, page, keyword: str) -> None:
        selectors = ["input[placeholder*='搜索']", "input[type='search']", "input"]
        target = None
        for selector in selectors:
            locator = page.locator(selector)
            if locator.count() > 0:
                target = locator.first
                break
        if target is None:
            raise RuntimeError("未找到搜索输入框")
        target.click()
        target.fill(keyword)
        target.press("Enter")
        page.wait_for_timeout(2200)

    def _open_first_note(self, task: TaskRecord, context, page):
        task_id = task.id
        before_url = page.url
        selectors = [
            "a[href*='/explore/']",
            "section a[href*='/explore/']",
            "[class*='note-item']",
            "[class*='cover']",
            "[class*='feed'] [role='button']",
        ]
        for selector in selectors:
            try:
                locator = page.locator(selector)
                count = locator.count()
                if count == 0:
                    continue
                self._event(task_id, "info", f"尝试点击结果卡片: {selector} (count={count})")
                for i in range(min(5, count)):
                    candidate = locator.nth(i)
                    if not candidate.is_visible():
                        continue
                    page = self._click_and_wait_navigation_or_popup(context, page, candidate)
                    if self._is_note_opened(page, before_url):
                        if task.request.exclude_ads and self._is_ad_note(page):
                            self._event(task_id, "info", "检测到疑似广告帖子，已退出并尝试下一个")
                            page = self._exit_note_to_results(page, before_url)
                            continue
                        self._event(task_id, "info", "已进入帖子详情页")
                        return page
            except Exception:
                continue

        # Fallback: JS在页面中直接点击可疑卡片
        self._event(task_id, "info", "常规选择器点击失败，尝试JS强制点击首个帖子")
        clicked = page.evaluate(
            """
            () => {
              const candidates = Array.from(document.querySelectorAll('a, div, section'))
                .filter((el) => {
                  const href = el.getAttribute && el.getAttribute('href');
                  const cls = (el.className || '').toString().toLowerCase();
                  const txt = (el.textContent || '').trim();
                  if (href && href.includes('/explore/')) return true;
                  if (cls.includes('note-item') || cls.includes('cover') || cls.includes('feed')) return true;
                  if (txt.length > 6 && txt.length < 80 && /[\\u4e00-\\u9fff]/.test(txt)) return true;
                  return false;
                });
              if (!candidates.length) return false;
              candidates[0].click();
              return true;
            }
            """
        )
        if clicked:
            page.wait_for_timeout(2200)
        if self._is_note_opened(page, before_url):
            if task.request.exclude_ads and self._is_ad_note(page):
                self._event(task_id, "info", "JS点击进入后检测为广告，已退出")
                page = self._exit_note_to_results(page, before_url)
            else:
                self._event(task_id, "info", "JS点击后已进入帖子详情页")
                return page
        raise RuntimeError("无法进入帖子详情页，请检查搜索结果页是否有可见笔记")

    def _click_and_wait_navigation_or_popup(self, context, page, locator):
        try:
            with context.expect_page(timeout=1200) as new_page_info:
                locator.click(timeout=1500)
            new_page = new_page_info.value
            new_page.wait_for_load_state("domcontentloaded", timeout=3000)
            return new_page
        except Exception:
            pass
        try:
            locator.click(timeout=1500)
            page.wait_for_timeout(1500)
        except Exception:
            pass
        return page

    @staticmethod
    def _is_note_opened(page, before_url: str) -> bool:
        current = page.url or ""
        if current != before_url and ("/explore/" in current or "xiaohongshu.com" in current):
            return True
        # 小红书经常是弹层详情，不跳URL：检测评论关键词或评论容器
        try:
            text = page.locator("body").inner_text(timeout=1200)
            if "评论" in text or "条评论" in text:
                return True
        except Exception:
            pass
        return False

    def _scroll_for_comments(self, page) -> None:
        # 优先滚动评论容器，失败再滚动页面
        selectors = [
            "[class*='comment']",
            "[class*='Comment']",
            "[class*='note-scroller']",
            "[class*='scroll']",
        ]
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if locator.count() == 0:
                    continue
                locator.evaluate("(el) => { el.scrollTop = (el.scrollTop || 0) + 900; }")
                return
            except Exception:
                continue
        page.mouse.wheel(0, 900)

    def _is_ad_note(self, page) -> bool:
        try:
            body_text = page.locator("body").inner_text(timeout=1500)
        except Exception:
            return False
        ad_markers = [
            "广告",
            "品牌合作",
            "商业合作",
            "赞助",
            "推广",
            "店铺",
            "商品橱窗",
            "立即购买",
            "购买链接",
        ]
        hit_count = sum(1 for m in ad_markers if m in body_text)
        return hit_count >= 2

    def _is_unavailable_note(self, page) -> bool:
        try:
            body_text = page.locator("body").inner_text(timeout=1500)
        except Exception:
            return False
        # 有评论区特征时，不应误判为不可浏览
        comment_markers = ["评论", "条评论", "发布评论", "展开更多回复"]
        if any(m in body_text for m in comment_markers):
            return False
        strong_markers = [
            "当前笔记暂时无法浏览",
            "请打开小红书App扫码查看",
            "仅在App内查看",
            "内容暂不可见",
            "该内容无法查看",
        ]
        weak_markers = ["扫码查看", "打开小红书App"]
        hit_strong = sum(1 for m in strong_markers if m in body_text)
        hit_weak = sum(1 for m in weak_markers if m in body_text)
        return hit_strong >= 1 or hit_weak >= 2

    def _exit_note_to_results(self, page, before_url: str):
        # 优先关闭弹层
        close_selectors = [
            "[class*='close']",
            "[aria-label='关闭']",
            "button:has-text('关闭')",
        ]
        for selector in close_selectors:
            try:
                locator = page.locator(selector)
                if locator.count() > 0:
                    locator.first.click(timeout=800)
                    page.wait_for_timeout(900)
                    return page
            except Exception:
                continue
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(600)
        except Exception:
            pass
        # URL跳转场景直接后退
        try:
            if page.url != before_url:
                page.go_back(timeout=2500)
                page.wait_for_timeout(900)
        except Exception:
            pass
        return page

    def _extract_comment_candidates(self, page) -> list[dict]:
        dom_rows = self._extract_comment_items_dom(page)
        if dom_rows:
            return dom_rows

        lines: list[str] = []
        candidates = [
            "[class*='comment']",
            "[class*='Comment']",
            "section",
            "main",
            "body",
        ]
        for selector in candidates:
            try:
                locator = page.locator(selector)
                if locator.count() == 0:
                    continue
                block_text = locator.first.inner_text(timeout=2500)
                block_lines = [line.strip() for line in block_text.splitlines() if line.strip()]
                lines.extend(block_lines)
                if len(lines) > 250:
                    break
            except Exception:
                continue
        if not lines:
            raw_text = page.locator("body").inner_text(timeout=5000)
            lines = [line.strip() for line in raw_text.splitlines() if line.strip()]

        rows: list[dict] = []
        for line in lines:
            if len(line) < 6 or len(line) > 120:
                continue
            if "登录" in line or "发布" in line or "下载" in line:
                continue
            # 优先匹配 "用户名: 内容" 风格
            m = re.match(r"^([^:：]{1,20})[:：]\s*(.+)$", line)
            if m:
                rows.append(
                    {
                        "username": m.group(1).strip(),
                        "content": m.group(2).strip(),
                        "timestamp": "",
                        "likes": None,
                        "source": "xhs_web_comment",
                    }
                )
                continue
            # 次优：疑似评论文本
            if self._looks_like_comment(line):
                rows.append(
                    {
                        "username": "unknown",
                        "content": line,
                        "timestamp": "",
                        "likes": None,
                        "source": "xhs_web_comment",
                    }
                )
        return rows

    def _extract_comment_items_dom(self, page) -> list[dict]:
        try:
            rows = page.evaluate(
                """
                () => {
                  const out = [];
                  const nodes = Array.from(document.querySelectorAll("[class*='comment'], [class*='Comment']"));
                  for (const node of nodes) {
                    const text = (node.innerText || "").trim();
                    if (!text) continue;
                    const lines = text.split("\\n").map(x => x.trim()).filter(Boolean);
                    if (!lines.length) continue;
                    let username = "unknown";
                    let content = "";
                    if (lines.length >= 2) {
                      username = lines[0].slice(0, 20);
                      content = lines.slice(1).join(" ").slice(0, 180);
                    } else {
                      content = lines[0].slice(0, 180);
                    }
                    out.push({ username, content });
                    if (out.length >= 200) break;
                  }
                  return out;
                }
                """
            )
        except Exception:
            return []
        result: list[dict] = []
        for row in rows or []:
            username = str(row.get("username", "unknown")).strip()[:20]
            content = str(row.get("content", "")).strip()
            if not content or not self._looks_like_comment(content):
                continue
            result.append(
                {
                    "username": username if username else "unknown",
                    "content": content,
                    "timestamp": "",
                    "likes": None,
                    "source": "xhs_web_comment",
                }
            )
        return result

    def _sanitize_comment_candidates(self, rows: list[dict], keyword: str) -> list[dict]:
        sanitized: list[dict] = []
        for row in rows:
            username = self._normalize_username(str(row.get("username", "unknown")))
            content = self._normalize_comment_text(str(row.get("content", "")))
            if not self._is_valid_comment_candidate(username, content, keyword):
                continue
            sanitized.append(
                {
                    "username": username,
                    "content": content,
                    "timestamp": row.get("timestamp", ""),
                    "likes": row.get("likes"),
                    "source": row.get("source", "xhs_web_comment"),
                }
            )
        return self._dedupe(sanitized)

    @staticmethod
    def _normalize_username(username: str) -> str:
        value = (username or "").strip()
        value = re.sub(r"^作者[:：]?\s*", "", value)
        if not value:
            return "unknown"
        if len(value) > 24:
            return value[:24]
        return value

    def _normalize_comment_text(self, content: str) -> str:
        value = (content or "").strip()
        replacements = [
            r"置顶评论",
            r"展开\s*\d+\s*条回复",
            r"赞\s*\d*",
            r"\b回复\b",
            r"作者[:：]?",
            r"说点什么\.\.\.",
            r"这是一片荒地点击评论",
            r"点击评论",
            r"-\s*THE END\s*-",
        ]
        for pattern in replacements:
            value = re.sub(pattern, " ", value)
        value = re.sub(r"\d{4}-\d{2}-\d{2}", " ", value)
        value = re.sub(r"\d{2}-\d{2}", " ", value)
        value = re.sub(r"\d+\s*天前", " ", value)
        value = re.sub(r"[省市区县][\s\d]{0,3}$", " ", value)
        value = re.sub(r"\b\d{1,4}\b", " ", value)
        value = re.sub(r"\s+", " ", value).strip(" -:：")
        return value

    def _is_valid_comment_candidate(self, username: str, content: str, keyword: str) -> bool:
        if not content or len(content) < 2:
            return False
        invalid_user_patterns = [
            r"^共\s*\d+\s*条评论$",
            r"^地址$",
            r"^电话$",
        ]
        if any(re.fullmatch(p, username) for p in invalid_user_patterns):
            return False
        invalid_content_markers = [
            "行吟信息科技",
            "上海市黄浦区",
            "当前笔记暂时无法浏览",
            "下载小红书",
            "用户协议",
            "隐私政策",
            "客服",
        ]
        if any(marker in content for marker in invalid_content_markers):
            return False
        if "作者" in content and keyword not in content:
            return False
        if len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9_]+", content)) > 40:
            return False
        if len(re.findall(r"(?:[一二三四五六七八九十]|\d)+", content)) > 8:
            return False
        return self._looks_like_comment(content)

    @staticmethod
    def _looks_like_comment(text: str) -> bool:
        blacklist = ["关注", "点赞", "收藏", "转发", "首页", "消息", "发现", "小红书", "客服", "隐私", "协议"]
        if any(k in text for k in blacklist):
            return False
        return bool(re.search(r"[\u4e00-\u9fff]{4,}", text))

    @staticmethod
    def _dedupe(rows: list[dict]) -> list[dict]:
        seen: set[str] = set()
        out: list[dict] = []
        for row in rows:
            key = f"{row.get('username')}|{row.get('content')}"
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
        return out

    def _capture_stage(self, task_id: str, page, stage: str) -> None:
        ts = int(time.time() * 1000)
        path = self.settings.runtime_dir / "screenshots" / f"{task_id}_{stage}_{ts}.png"
        try:
            page.screenshot(path=str(path), full_page=True)
            self._event(task_id, "snapshot", f"{stage}: {str(Path(path).resolve())}")
        except Exception:
            return

    @staticmethod
    def _safe_keyword(value: str) -> str:
        result = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", value or "")
        return result[:24] if result else "销售线索"

    def _score_leads(self, comments: list[dict], keyword: str, require_contact: bool, customer_intent_required: bool) -> list[dict]:
        strong_intent_words = [
            "想买",
            "想要",
            "求购",
            "收一个",
            "蹲一个",
            "准备买",
            "准备入",
            "想入",
            "入手",
            "怎么买",
            "哪里买",
            "求链接",
            "求店铺",
            "求推荐",
            "多少钱",
            "价格",
            "报价",
            "有货吗",
            "下单",
            "怎么买到",
            "怎么购买",
            "代买",
            "还有卖吗",
            "在哪下单",
            "能帮忙代买",
        ]
        medium_intent_words = [
            "值得买吗",
            "值不值得",
            "质量怎么样",
            "做工怎么样",
            "尺寸",
            "多大",
            "细节",
            "发货",
            "补货",
            "真假",
            "色差",
            "哪里能买",
            "怎么买啊",
            "在哪里买",
            "还有吗",
            "有现货吗",
            "预算",
            "渠道",
            "杯套是买杯子送的吗",
            "整体高度",
            "多高",
            "保温效果",
            "软件下单",
        ]
        business_words = [
            "采购",
            "批发",
            "代理",
            "合作",
            "咨询",
            "样品",
            "试用",
        ]
        negative_words = [
            "已买",
            "买过了",
            "不买",
            "不想买",
            "看看就行",
            "路过",
            "无语",
            "笑死",
            "壁纸",
            "表情包",
            "哈哈哈",
            "路人",
        ]
        keyword_terms = self._keyword_terms(keyword)
        leads: list[dict] = []
        for row in comments:
            content = str(row.get("content", ""))
            if not content:
                continue
            normalized = re.sub(r"\s+", "", content)
            score = 0
            reasons: list[str] = []
            matched_keyword_terms = [term for term in keyword_terms if term and term in normalized]
            if keyword and keyword in normalized:
                score += 24
                reasons.append(f"直接提及关键词:{keyword}")
            elif len(matched_keyword_terms) >= 2:
                score += 20
                reasons.append(f"提及关键词片段:{'/'.join(matched_keyword_terms[:3])}")
            elif len(matched_keyword_terms) == 1:
                score += 10
                reasons.append(f"提及相关词:{matched_keyword_terms[0]}")

            strong_hits = [word for word in strong_intent_words if word in normalized]
            medium_hits = [word for word in medium_intent_words if word in normalized]
            business_hits = [word for word in business_words if word in normalized]
            negative_hits = [word for word in negative_words if word in normalized]

            if strong_hits:
                score += 24 + 6 * min(2, len(strong_hits) - 1)
                reasons.append(f"强购买意向:{'、'.join(strong_hits[:3])}")
            if medium_hits:
                score += 12 + 4 * min(2, len(medium_hits) - 1)
                reasons.append(f"咨询/比较意向:{'、'.join(medium_hits[:3])}")
            if business_hits:
                score += 10
                reasons.append(f"商务意向:{'、'.join(business_hits[:2])}")
            has_contact = self._has_contact_signal(content)
            if has_contact:
                score += 20
                reasons.append("发现联系方式或留资线索")
            if require_contact and has_contact:
                score += 8
                reasons.append("用户要求联系方式，当前评论满足")

            if negative_hits:
                score -= 18
                reasons.append(f"弱化信号:{'、'.join(negative_hits[:2])}")

            has_purchase_intent = bool(strong_hits or medium_hits or business_hits)
            if re.search(r"(可以.*(哪里买|怎么买|下单)|能.*代买|还有卖吗|有推荐吗)", normalized):
                score += 18
                has_purchase_intent = True
                reasons.append("购买咨询句式")
            if re.search(r"[?？]$", content):
                score += 4
                reasons.append("明确提问")
            if customer_intent_required and not has_purchase_intent and not has_contact:
                continue
            score = min(score, 100)
            if score < 28:
                continue
            level = "high" if score >= 68 else "medium" if score >= 45 else "low"
            leads.append(
                {
                    "username": row.get("username", "unknown"),
                    "content": content,
                    "lead_score": score,
                    "lead_level": level,
                    "reasons": reasons,
                    "has_contact": has_contact,
                    "intent_signals": strong_hits + medium_hits + business_hits,
                    "next_action": self._build_next_action(level, has_contact, require_contact),
                    "source": row.get("source", "xhs_web_comment"),
                }
            )
        # 去重并按得分排序
        uniq: dict[str, dict] = {}
        for lead in leads:
            key = f"{lead.get('username')}|{lead.get('content')}"
            prev = uniq.get(key)
            if not prev or lead["lead_score"] > prev["lead_score"]:
                uniq[key] = lead
        return sorted(uniq.values(), key=lambda x: x["lead_score"], reverse=True)

    def _refine_leads_with_llm(self, task: TaskRecord, comments: list[dict], leads: list[dict], keyword: str) -> list[dict]:
        provider = (task.request.llm_provider or "").lower()
        api_key = ""
        base_url = ""
        model = ""
        if provider == "openai" and self.settings.openai_api_key:
            api_key = self.settings.openai_api_key
            base_url = self.settings.openai_base_url
            model = self.settings.openai_model
        elif provider == "deepseek" and self.settings.deepseek_api_key:
            api_key = self.settings.deepseek_api_key
            base_url = self.settings.deepseek_base_url
            model = self.settings.deepseek_model
        if not api_key:
            return self._dedupe_leads(leads)

        # 先用规则筛一轮候选，再让LLM做“谁像潜在买家”的复判
        candidate_pool = []
        for idx, row in enumerate(comments[:80], start=1):
            content = str(row.get("content", ""))
            if len(content) < 3:
                continue
            if keyword in content or re.search(r"(想|买|求|要|推荐|哪里|链接|价格|保温|下单|代买|现货|怎么买)", content):
                candidate_pool.append(
                    {
                        "id": idx,
                        "username": row.get("username", "unknown"),
                        "content": content,
                    }
                )
        if not candidate_pool:
            return self._dedupe_leads(leads)

        try:
            client = OpenAI(api_key=api_key, base_url=base_url)
            prompt = (
                "你是销售线索判断器。请从候选评论中找出真正可能购买或继续咨询的潜在客户，只输出JSON。\n"
                "返回格式: {selected:[{id,lead_level,reason}], rejected_ids:[...]}\n"
                f"商品关键词: {keyword}\n"
                "判断标准:\n"
                "1. 明确想买、问怎么买、问链接、问价格、问下单、问推荐，优先选中。\n"
                "2. 明显是作者回复、评论统计、企业地址电话、纯夸奖、纯闲聊，不选。\n"
                "3. 如果评论体现选购比较、咨询细节、购买前犹豫，也可算潜客。\n"
                f"目标潜客数: {max(task.request.target_leads * 3, 8)}\n"
                f"候选评论: {json.dumps(candidate_pool, ensure_ascii=False)}"
            )
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": "只输出JSON，不要解释。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
            )
            content = resp.choices[0].message.content or "{}"
            parsed = json.loads(self._extract_json(content))
            selected = parsed.get("selected", [])
        except Exception:
            return self._dedupe_leads(leads)

        lead_map = {f"{x.get('username')}|{x.get('content')}": dict(x) for x in leads}
        candidate_by_id = {c["id"]: c for c in candidate_pool}
        for item in selected:
            candidate = candidate_by_id.get(int(item.get("id", 0)))
            if not candidate:
                continue
            level = str(item.get("lead_level", "medium")).lower()
            if level not in {"high", "medium", "low"}:
                level = "medium"
            score = 76 if level == "high" else 58 if level == "medium" else 40
            reason = str(item.get("reason", "LLM判断为潜在买家"))
            lead = {
                "username": candidate.get("username", "unknown"),
                "content": candidate.get("content", ""),
                "lead_score": score,
                "lead_level": level,
                "reasons": [reason, "LLM复判通过"],
                "has_contact": self._has_contact_signal(candidate.get("content", "")),
                "intent_signals": [],
                "next_action": self._build_next_action(level, self._has_contact_signal(candidate.get("content", "")), task.request.require_contact),
                "source": "xhs_web_comment",
            }
            key = f"{lead.get('username')}|{lead.get('content')}"
            prev = lead_map.get(key)
            if not prev or lead["lead_score"] > prev.get("lead_score", 0):
                lead_map[key] = lead
        return sorted(lead_map.values(), key=lambda x: x.get("lead_score", 0), reverse=True)

    @staticmethod
    def _extract_json(content: str) -> str:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end == -1:
            return "{}"
        return content[start : end + 1]

    @staticmethod
    def _has_contact_signal(content: str) -> bool:
        text = content or ""
        # 常见联系方式关键词
        if re.search(r"(VX|vx|V信|微信|电话|手机号|QQ|联系我|私信我|联系方式|加我|v我|扣我)", text):
            return True
        # 手机号 / 座机 / QQ号 / 微信号样式
        if re.search(r"(1[3-9]\d{9})", text):
            return True
        if re.search(r"(\d{3,4}-\d{7,8})", text):
            return True
        if re.search(r"(qq[:：]?\s*\d{5,12})", text, flags=re.IGNORECASE):
            return True
        if re.search(r"(v|vx|wx)[:：\s]?[a-zA-Z][-_a-zA-Z0-9]{5,20}", text, flags=re.IGNORECASE):
            return True
        return False

    @staticmethod
    def _keyword_terms(keyword: str) -> list[str]:
        value = (keyword or "").strip()
        if not value:
            return []
        terms = [value]
        pieces = re.split(r"[、,\s]+", value)
        terms.extend(x for x in pieces if len(x) >= 2)
        # 常见商品词拆分，便于命中“卡芙卡”“手办”这类片段
        for token in ["手办", "课程", "手机", "手表", "游戏机", "灭火器", "键盘"]:
            if token in value and token not in terms:
                terms.append(token)
                left = value.replace(token, "").strip()
                if len(left) >= 2:
                    terms.append(left)
        uniq: list[str] = []
        for item in terms:
            if item and item not in uniq:
                uniq.append(item)
        return uniq

    @staticmethod
    def _build_next_action(level: str, has_contact: bool, require_contact: bool) -> str:
        if has_contact:
            return "优先跟进已留资评论"
        if level == "high":
            return "建议优先私信，引导留下联系方式"
        if level == "medium" and require_contact:
            return "建议继续观察并优先筛查后续留资回复"
        return "建议加入潜客池继续观察"

    @staticmethod
    def _dedupe_leads(leads: list[dict]) -> list[dict]:
        uniq: dict[str, dict] = {}
        for lead in leads:
            key = f"{lead.get('username')}|{lead.get('content')}"
            if key not in uniq or lead.get("lead_score", 0) > uniq[key].get("lead_score", 0):
                uniq[key] = lead
        return sorted(uniq.values(), key=lambda x: x.get("lead_score", 0), reverse=True)

    @staticmethod
    def _build_assistant_message(leads: list[dict], target_leads: int) -> str:
        if not leads:
            return "本轮未找到满足条件的潜客评论，建议放宽筛选条件或更换关键词后重试。"
        top = leads[:target_leads]
        names = [str(x.get("username", "unknown")) for x in top]
        if len(top) < target_leads:
            return f"本轮筛选出 {len(top)} 位潜客，未达到目标 {target_leads} 位：{', '.join(names)}。建议扩大帖子范围或放宽筛选条件。"
        return f"本轮已筛选出 {len(top)} 位潜客（目标 {target_leads} 位）：{', '.join(names)}。"

    @staticmethod
    def _event(task_id: str, event_type: str, message: str) -> None:
        store.append_task_event(
            task_id,
            {
                "ts": datetime.utcnow().isoformat() + "Z",
                "type": event_type,
                "message": message,
            },
        )
