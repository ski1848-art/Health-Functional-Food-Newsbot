"""
tests/test_workflow.py — GitHub Actions workflow 파일 검증
"""
import os
import sys

import pytest
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

WORKFLOW_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".github", "workflows", "main.yml"
)

REQUIRED_ENV_VARS = [
    "OPENAI_API_KEY",
    "SLACK_BOT_TOKEN",
    "SLACK_CHANNEL_ID",
    "NAVER_CLIENT_ID",
    "NAVER_CLIENT_SECRET",
]


class TestWorkflowFile:
    """6.7 test_workflow_file — main.yml YAML 파싱으로 cron 및 env 블록 검증"""

    @pytest.fixture(scope="class")
    def workflow(self):
        """main.yml을 파싱하여 반환."""
        with open(WORKFLOW_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)

    def test_workflow_file_exists(self):
        """main.yml 파일이 존재해야 한다."""
        assert os.path.isfile(WORKFLOW_PATH), f"workflow 파일이 없습니다: {WORKFLOW_PATH}"

    @staticmethod
    def _on_block(workflow):
        # YAML에서 'on'은 Python 예약어라 True로 파싱될 수 있음
        on_block = workflow.get("on") or workflow.get(True) or {}
        return on_block if isinstance(on_block, dict) else {}

    def test_workflow_cron_expression(self, workflow):
        """예비 예약 cron 은 '30 1 * * 1-5'(평일 KST 10:30)여야 한다.

        정시 발송은 애널리틱스 서버가 10:30 에 workflow_dispatch 로 깨운다.
        예비 예약이 10:30 보다 이르면 서버보다 먼저 보내 버리므로 10:30 으로 맞춘다.
        """
        schedules = self._on_block(workflow).get("schedule", [])
        cron_expressions = [s.get("cron") for s in schedules if isinstance(s, dict)]
        assert cron_expressions == ["30 1 * * 1-5"], (
            f"예비 예약은 '30 1 * * 1-5' 하나여야 합니다. 현재 cron: {cron_expressions}"
        )

    def test_workflow_dispatch_kept_with_force_input(self, workflow):
        """서버가 부르는 workflow_dispatch 는 반드시 있어야 하고, 손으로 다시 보내기(force)를 받는다."""
        on_block = self._on_block(workflow)
        assert "workflow_dispatch" in on_block, "workflow_dispatch 가 없으면 서버가 봇을 깨울 수 없습니다."
        inputs = (on_block.get("workflow_dispatch") or {}).get("inputs", {})
        assert inputs.get("force", {}).get("default") is False, "force 기본값은 false 여야 합니다."

    def test_workflow_concurrency_queues_runs(self, workflow):
        """동시에 깨워지면 줄을 세운다(취소하지 않는다) — 뒤 실행이 '오늘 이미 보냄'에서 걸러지게."""
        concurrency = workflow.get("concurrency") or {}
        assert concurrency.get("group"), "concurrency group 이 없습니다."
        assert concurrency.get("cancel-in-progress") is False, "진행 중 실행을 취소하면 안 됩니다."

    def test_workflow_guard_runs_before_bot(self, workflow):
        """'오늘 이미 보냈나' 확인이 봇 실행보다 먼저 있고, 봇 실행은 그 결과를 따른다."""
        steps = workflow["jobs"]["run-bot"]["steps"]
        ids = [s.get("id") for s in steps]
        assert "guard" in ids, "guard 단계가 없습니다."
        guard_idx = ids.index("guard")
        run_idx = next(i for i, s in enumerate(steps) if s.get("run") == "python main.py")
        assert guard_idx < run_idx, "guard 는 봇 실행보다 먼저 있어야 합니다."
        assert steps[run_idx].get("if") == "steps.guard.outputs.skip != 'true'"
        assert workflow.get("permissions", {}).get("actions") == "read", "실행 기록 조회에 actions: read 가 필요합니다."

    def test_workflow_env_contains_required_vars(self, workflow):
        """env 블록에 필수 환경 변수가 모두 포함되어야 한다."""
        jobs = workflow.get("jobs", {})
        all_env_keys = set()

        for job_name, job in jobs.items():
            steps = job.get("steps", [])
            for step in steps:
                env = step.get("env", {})
                all_env_keys.update(env.keys())

        for var in REQUIRED_ENV_VARS:
            assert var in all_env_keys, (
                f"필수 환경 변수 '{var}'가 workflow env 블록에 없습니다."
            )

    def test_workflow_has_python_setup(self, workflow):
        """Python 설치 스텝이 포함되어야 한다."""
        jobs = workflow.get("jobs", {})
        found_python_setup = False

        for job_name, job in jobs.items():
            steps = job.get("steps", [])
            for step in steps:
                uses = step.get("uses", "")
                if "setup-python" in uses:
                    found_python_setup = True
                    break

        assert found_python_setup, "Python 설치 스텝(setup-python)이 없습니다."

    def test_workflow_has_checkout_step(self, workflow):
        """checkout 스텝이 포함되어야 한다."""
        jobs = workflow.get("jobs", {})
        found_checkout = False

        for job_name, job in jobs.items():
            steps = job.get("steps", [])
            for step in steps:
                uses = step.get("uses", "")
                if "checkout" in uses:
                    found_checkout = True
                    break

        assert found_checkout, "checkout 스텝이 없습니다."
