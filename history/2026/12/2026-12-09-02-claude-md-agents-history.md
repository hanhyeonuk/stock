---
date: 2026-12-09
type: 설정
scope: CLAUDE.md, .claude/agents/, history/, .gitignore, README.md
---

# 코드 명세(CLAUDE.md), 서브에이전트 5종, 변경 기록 폴더 도입

## 요청과 배경

프로젝트 구조 재정비를 시작하며 작업 방식을 정했다.

- `CLAUDE.md`는 코드를 쓰는 곳이 아니라 **코드 명세**를 두는 곳이다.
- 코드는 구현 에이전트가 작성하고, 리뷰 에이전트가 검토한다. 메인 Claude가 검토 결과를 확인해 문제점과 해결 방안을 구현 에이전트에게 다시 지시한다.
- 변경 사항은 `CLAUDE.md`가 아니라 별도 기록 폴더에 파일로 남긴다.

## 변경 내용

- **`CLAUDE.md` 신설**: 현재 상태의 명세만 담는다.
  - §1 작업 방식: 메인은 조율만 하고, 구현 → 검토 → 재확인 → 수정을 반복한다(차단 0건까지, 최대 3회).
  - §2 개요, §3 모듈 계약
  - §4 불변 조건: 같은 `evaluate()`, 미래 데이터 차단, 설정은 `config.py`에만, 전략 변경 검증, API 대체 경로, Python 3.9
  - §5 코딩 규약, §6 검증 명령, §7 기록 규칙
- **서브에이전트 5종** (`.claude/agents/`): 모두 마지막 줄에 `[Agent: 이름 적용됨]` 출력.

  | 에이전트 | 역할 | 도구 |
  |---|---|---|
  | `code-writer` | 구현·수정 | Read, Write, Edit, Grep, Glob, Bash, PowerShell |
  | `code-reviewer` | 검토 (읽기 전용) | Read, Grep, Glob |
  | `test-writer` | pytest 테스트 | Read, Write, Edit, Grep, Glob, Bash, PowerShell |
  | `backtest-analyst` | 전략 변경 검증 | Read, Grep, Glob, Bash, PowerShell |
  | `history-recorder` | 변경 기록 작성 | Read, Write, Glob, Grep, Bash |

  예시로 받은 역할(frontend-dev 등) 대신 이 프로젝트(파이썬 주식 스크리너)에 맞는 역할로 정했다. `backtest-analyst`와 `history-recorder`는 전략 검증 규칙과 기록 규칙을 맡기기 위해 추가했다.
- **`history/` 신설**: `README.md`(규칙), `_template.md`(양식), 날짜별 폴더 `YYYY/MM/`.
- **`.gitignore`**: `.claude/settings.local.json` 제외 추가. `.claude/agents/`는 커밋 대상.
- **`README.md`**: 폴더 구조에 `CLAUDE.md`, `.claude/agents/`, `history/`, `docs/` 추가.

## 변경 파일

| 파일 | 내용 |
|---|---|
| `CLAUDE.md` | 신규, 코드 명세 |
| `.claude/agents/code-writer.md` 외 4개 | 신규, 서브에이전트 정의 |
| `history/README.md`, `history/_template.md` | 신규, 기록 규칙과 양식 |
| `history/2026/12/2026-12-09-01-baseline-before-restructure.md` | 신규, 재정비 전 상태 소급 기록 |
| `.gitignore`, `README.md` | 수정 |

## 코드 리뷰 (code-reviewer)

해당 없음. 프로덕션 코드 변경이 없고, 에이전트 체계를 만드는 작업이라 메인 Claude가 직접 작성했다.

## 테스트와 검증

- 서브에이전트 5개 파일을 스크립트로 점검했고 모두 통과했다.
  - 첫 줄부터 `---`로 감싼 YAML 프런트매터
  - `name`, `description`, `tools` 존재
  - `name` = 파일 이름, 소문자·숫자·하이픈만
  - 알려진 도구 이름만 사용
  - 리뷰어는 읽기 도구만
  - 마지막 줄이 `[Agent: 이름 적용됨]`
- `CLAUDE.md`의 모듈 계약은 현재 코드의 함수 목록과 대조해 작성했다.

## 전략 영향 (전략 변경일 때만, 아니면 "해당 없음")

해당 없음.

## 남은 일과 주의

- 새 에이전트는 Claude Code 세션을 새로 시작하거나 터미널에서 `/agents`를 열면 목록에 나타난다. 실제 위임과 `[Agent: … 적용됨]` 출력은 다음 작업에서 확인한다.
- 재정비 대상 목록은 `2026-12-09-01-baseline-before-restructure.md`의 "남은 일과 주의"에 있다.
- 커밋하지 않았다.
