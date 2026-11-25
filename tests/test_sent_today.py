"""
tests/test_sent_today.py — '오늘 이미 보냈나' 확인 스크립트(scripts/sent_today.sh) 검증

깃허브는 부르지 않는다. 가짜 gh 를 PATH 앞에 두고, gh 가 받은 주소를 기록하게 한다.
(실제 깃허브의 날짜 범위 거르기 형식은 2026-11-25 실제 조회로 확인함:
 created=2026-11-22T15:00:00Z..2026-11-23T15:00:00Z → 11-23 실행 1건)
"""
import json
import os
import shutil
import stat
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "sent_today.sh")


def _fake_gh(tmp_path, body):
    """가짜 gh: 받은 인자를 gh_args.txt 에 남기고 body 를 실행한다."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)  # 한 시험에서 여러 번 돌릴 수 있게
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$@" > "{tmp_path}/gh_args.txt"\n'
        f"{body}\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    return bin_dir


def _run(tmp_path, gh_body, **env_extra):
    bin_dir = _fake_gh(tmp_path, gh_body)
    out_file = tmp_path / "out.txt"
    # 앞선 실행의 흔적을 지운다(같은 시험에서 두 번 돌릴 때 결과가 섞이지 않게)
    for leftover in (out_file, tmp_path / "gh_args.txt"):
        if leftover.exists():
            leftover.unlink()
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(out_file),
        "GITHUB_REPOSITORY": "owner/repo",
        "GITHUB_RUN_ID": "777",
        "TODAY_KST": "2026-11-25",
    }
    env.update(env_extra)
    proc = subprocess.run(["bash", SCRIPT], env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    output = out_file.read_text() if out_file.exists() else ""
    args_file = tmp_path / "gh_args.txt"
    gh_args = args_file.read_text() if args_file.exists() else ""
    return output.strip(), gh_args


def test_already_sent_today_skips(tmp_path):
    out, gh_args = _run(tmp_path, 'echo 1')
    assert out == "skip=true"
    # KST 11-25 하루 = UTC 11-24 15:00 ~ 11-25 15:00, 성공한 실행만, 지금 실행은 제외
    assert "repos/owner/repo/actions/workflows/main.yml/runs?status=success" in gh_args
    assert "created=2026-11-24T15:00:00Z..2026-11-25T15:00:00Z" in gh_args
    assert "select(.id != 777)" in gh_args


def test_not_sent_today_sends(tmp_path):
    out, _ = _run(tmp_path, 'echo 0')
    assert out == "skip=false"


def test_lookup_failure_sends_anyway(tmp_path):
    """조회가 실패하면 보낸다 — 하루를 놓치는 것보다 두 번 가는 게 낫다."""
    out, _ = _run(tmp_path, 'echo "HTTP 502" >&2; exit 1')
    assert out == "skip=false"


def test_garbage_output_sends_anyway(tmp_path):
    out, _ = _run(tmp_path, 'echo "not-a-number"')
    assert out == "skip=false"


def test_force_always_sends_without_lookup(tmp_path):
    out, gh_args = _run(tmp_path, 'echo 3', FORCE="true")
    assert out == "skip=false"
    assert gh_args == "", "force 면 조회하지 않는다"


def test_late_fallback_after_midnight_is_skipped(tmp_path):
    """예비 예약이 하루를 넘겨 다음 날 00:30 에 돌면 한밤중 발송 대신 건너뛴다(그날 10:30 정시 발송에 맡김)."""
    out, gh_args = _run(tmp_path, 'echo 0', GITHUB_EVENT_NAME="schedule", NOW_KST_HHMM="0030")
    assert out == "skip=true"
    assert gh_args == "", "시각만으로 판단 — 조회하지 않는다"


def test_fallback_at_or_after_1030_checks_today(tmp_path):
    out, _ = _run(tmp_path, 'echo 0', GITHUB_EVENT_NAME="schedule", NOW_KST_HHMM="1030")
    assert out == "skip=false"
    out, _ = _run(tmp_path, 'echo 1', GITHUB_EVENT_NAME="schedule", NOW_KST_HHMM="1712")
    assert out == "skip=true"


def test_server_dispatch_is_not_time_gated(tmp_path):
    """서버·손 실행(workflow_dispatch)은 시각과 상관없이 오늘 기록만 본다."""
    out, _ = _run(tmp_path, 'echo 0', GITHUB_EVENT_NAME="workflow_dispatch", NOW_KST_HHMM="0905")
    assert out == "skip=false"


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq 필요")
@pytest.mark.parametrize(
    "runs, expected",
    [
        ([{"id": 777}, {"id": 5}], "skip=true"),   # 지금 실행 말고 성공 1건 → 건너뜀
        ([{"id": 777}], "skip=false"),             # 지금 실행뿐 → 보냄
        ([], "skip=false"),
    ],
)
def test_real_jq_expression_on_github_shape(tmp_path, runs, expected):
    """가짜 gh 가 스크립트의 --jq 식을 진짜 jq 로 깃허브 응답 모양에 적용한다(식이 깨지면 여기서 잡힌다)."""
    fixture = tmp_path / "runs.json"
    fixture.write_text(json.dumps({"total_count": len(runs), "workflow_runs": runs}))
    body = (
        'expr=""; while [ $# -gt 0 ]; do if [ "$1" = "--jq" ]; then expr="$2"; fi; shift; done\n'
        f'jq -r "$expr" "{fixture}"'
    )
    out, _ = _run(tmp_path, body)
    assert out == expected


def test_day_boundary_new_year(tmp_path):
    """해가 바뀌는 날도 KST 하루 범위가 맞아야 한다."""
    _, gh_args = _run(tmp_path, 'echo 0', TODAY_KST="2027-01-01")
    assert "created=2026-12-31T15:00:00Z..2027-01-01T15:00:00Z" in gh_args


@pytest.mark.skipif(os.name == "nt", reason="bash 필요")
def test_script_is_valid_bash():
    proc = subprocess.run(["bash", "-n", SCRIPT], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
