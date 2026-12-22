"""Claude Code 훅(PreToolUse: Agent): 서브에이전트를 부를 때마다 사용자에게 알림을 띄운다.

표준 입력으로 받은 도구 호출 정보에서 에이전트 이름과 작업 설명을 꺼내
{"systemMessage": "..."} 형태로 출력한다. 실패해도 작업을 막지 않도록 항상 종료 코드 0.
"""
from __future__ import annotations

import json
import sys


def main() -> None:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    except ValueError:
        return
    tool_input = data.get("tool_input") or {}
    agent = tool_input.get("subagent_type") or "general-purpose"
    desc = (tool_input.get("description") or "").strip()
    message = f"[Agent 사용] {agent}" + (f" — {desc}" if desc else "")
    # ensure_ascii=True: Windows 콘솔 인코딩과 무관하게 한글이 깨지지 않게 \uXXXX로 보낸다
    print(json.dumps({"systemMessage": message}))


if __name__ == "__main__":
    main()
