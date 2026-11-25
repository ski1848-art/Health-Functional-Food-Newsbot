#!/usr/bin/env bash
# 오늘(KST) 이 봇이 이미 성공적으로 돌았으면 skip=true 를 낸다.
#
# 왜: 봇을 깨우는 곳이 셋이다 — ① 애널리틱스 서버(평일 10:30 정시) ② 깃허브 예비 예약(늦게 돈다)
#     ③ 사람이 손으로. 어느 쪽이 먼저 깨우든 슬랙에는 하루 한 번만 가야 한다.
#     동시에 깨워지면 main.yml 의 concurrency 가 한 번에 하나만 돌게 하고, 뒤에 도는 실행이 여기서 걸러진다.
#
# 규칙:
#   · 조회가 실패하면 skip=false(보낸다) — 하루를 통째로 놓치는 것보다 두 번 가는 쪽이 낫다.
#   · FORCE=true(손으로 "다시 보내기")면 무조건 보낸다.
#   · 예비 예약(schedule)이 KST 10:30 이전에 돌면 건너뛴다(하루를 넘겨 늦은 경우 — 한밤중 발송 방지).
#   · 지금 이 실행(GITHUB_RUN_ID)은 세지 않는다.
#
# 시험용 덮어쓰기: TODAY_KST=YYYY-MM-DD, NOW_KST_HHMM=HHMM, GITHUB_EVENT_NAME,
#                  GITHUB_REPOSITORY, GITHUB_RUN_ID, WORKFLOW_FILE
set -u

REPO="${GITHUB_REPOSITORY:-ski1848-art/Health-Functional-Food-Newsbot}"
RUN_ID="${GITHUB_RUN_ID:-0}"
WORKFLOW="${WORKFLOW_FILE:-main.yml}"
DAY="${TODAY_KST:-$(TZ=Asia/Seoul date +%Y-%m-%d)}"

emit() {
  echo "skip=$1"
  if [ -n "${GITHUB_OUTPUT:-}" ]; then
    echo "skip=$1" >> "$GITHUB_OUTPUT"
  fi
}

if [ "${FORCE:-false}" = "true" ]; then
  echo "손으로 다시 보내기(force) — 오늘 보낸 기록과 상관없이 보냅니다."
  emit false
  exit 0
fi

# 예비 예약이 하루를 넘겨 다음 날 0시~10시 반 사이에 돌면, 그날 10:30 정시 발송보다 먼저(한밤중에) 나가 버린다.
# 그래서 예비 예약(schedule)은 KST 10:30 이후에만 보낸다. 서버·손 실행은 시각과 상관없다.
NOW_HHMM="${NOW_KST_HHMM:-$(TZ=Asia/Seoul date +%H%M)}"
if [ "${GITHUB_EVENT_NAME:-}" = "schedule" ] && [[ "$NOW_HHMM" =~ ^[0-9]{4}$ ]] && [ "$((10#$NOW_HHMM))" -lt 1030 ]; then
  echo "예비 예약이 ${NOW_HHMM}(KST)에 돌았습니다 — 10:30 이전이라 오늘 정시 발송에 맡기고 건너뜁니다."
  emit true
  exit 0
fi

# KST 하루 = UTC 전날 15:00 ~ 당일 15:00
range="$(python3 -c '
import sys, datetime as d
day = d.datetime.strptime(sys.argv[1], "%Y-%m-%d")
start = day - d.timedelta(hours=9)
end = start + d.timedelta(days=1)
f = "%Y-%m-%dT%H:%M:%SZ"
print(start.strftime(f) + ".." + end.strftime(f))
' "$DAY" 2>/dev/null)"

if [ -z "$range" ]; then
  echo "날짜 계산 실패(${DAY}) — 확인 없이 보냅니다."
  emit false
  exit 0
fi

count="$(gh api "repos/${REPO}/actions/workflows/${WORKFLOW}/runs?status=success&created=${range}&per_page=50" \
  --jq "[.workflow_runs[] | select(.id != ${RUN_ID})] | length" 2>/dev/null)" || count=""

if ! [[ "$count" =~ ^[0-9]+$ ]]; then
  # 실행 화면 맨 위에 노란 경고로 보이게 한다 — 이게 반복되면 하루 두 번 발송될 수 있다.
  echo "::warning::오늘 실행 기록 조회 실패 — 확인 없이 보냅니다(같은 날 두 번 갈 수 있음)."
  emit false
  exit 0
fi

if [ "$count" -gt 0 ]; then
  echo "오늘(${DAY}) 이미 성공한 실행 ${count}건 — 이번 실행은 건너뜁니다."
  emit true
else
  echo "오늘(${DAY}) 성공한 실행 없음 — 보냅니다."
  emit false
fi
