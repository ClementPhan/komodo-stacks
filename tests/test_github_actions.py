import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIRECTORY = ROOT / ".github" / "workflows"
TEST_DIRECTORY = ROOT / "tests"
TEST_FILE_REFERENCE = re.compile(r"tests/[A-Za-z0-9_./-]*test_[A-Za-z0-9_-]+\.py")


class GitHubActionsTests(unittest.TestCase):
    def test_all_python_test_files_are_run_by_github_actions(self):
        test_files = {
            path.relative_to(ROOT).as_posix()
            for path in TEST_DIRECTORY.rglob("test_*.py")
        }
        workflow_run_commands = []
        for workflow_file in (
            *WORKFLOW_DIRECTORY.glob("*.yml"),
            *WORKFLOW_DIRECTORY.glob("*.yaml"),
        ):
            workflow = yaml.safe_load(
                workflow_file.read_text(encoding="utf-8")
            ) or {}
            jobs = workflow.get("jobs", {})
            if not isinstance(jobs, dict):
                continue
            for job in jobs.values():
                if not isinstance(job, dict):
                    continue
                steps = job.get("steps", [])
                if not isinstance(steps, list):
                    continue
                for step in steps:
                    if isinstance(step, dict) and isinstance(step.get("run"), str):
                        workflow_run_commands.append(step["run"])

        scheduled_tests = {
            test_file
            for command in workflow_run_commands
            for test_file in TEST_FILE_REFERENCE.findall(command)
        }
        self.assertEqual(
            test_files,
            scheduled_tests,
            "GitHub Actions must run every Python test file",
        )


if __name__ == "__main__":
    unittest.main()
