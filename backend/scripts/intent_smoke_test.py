from __future__ import annotations

from app.modules.agent.task_intent import parse_task_intent


def run() -> None:
    cases = [
        ("我希望你帮我找一下需要卡芙卡手办的客户，给我找3个客户联系方式。", "卡芙卡手办", 3, True),
        ("寻找三位有意购买卡芙卡手办的潜在客户联系方式。", "卡芙卡手办", 3, True),
        ("帮我找流萤手办客户，收集5个联系方式", "流萤手办", 5, True),
        ("找一下小米14手机的客户，收集2位联系方式", "小米14手机", 2, True),
        ("帮我筛选考研英语课程客户，找4个有意向的", "考研英语课程", 4, False),
        ("需要车载灭火器的客户，整理3位", "车载灭火器", 3, False),
        ("寻找买Switch游戏机的客户，收集3个微信", "Switch游戏机", 3, True),
        ("请帮我找AppleWatch手表客户，3位，优先电话", "AppleWatch手表", 3, True),
        ("帮我找LABUBU手办潜在客户，找6个联系方式", "LABUBU手办", 6, True),
        ("我需要摄影培训课程客户，收集3个", "摄影培训课程", 3, False),
    ]

    for idx, (text, expected_keyword, expected_target, expected_contact) in enumerate(cases, start=1):
        result = parse_task_intent(text, "rule")
        assert result["keyword"] == expected_keyword, f"case {idx} keyword failed: {result}"
        assert result["search_term"] == expected_keyword, f"case {idx} search_term failed: {result}"
        assert result["target_leads"] == expected_target, f"case {idx} target_leads failed: {result}"
        assert result["require_contact"] == expected_contact, f"case {idx} require_contact failed: {result}"
        print(f"case {idx} ok -> {result['keyword']} / {result['target_leads']} / {result['require_contact']}")

    print(f"ALL PASSED: {len(cases)} cases")


if __name__ == "__main__":
    run()
