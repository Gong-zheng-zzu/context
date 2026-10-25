"""Behavioral API routing checks for the compact memory composer."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]


class CaregiverMemoryWorkflowTests(unittest.TestCase):
    def test_memory_actions_use_real_contract_and_never_the_research_agent(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node unavailable')
        result = subprocess.run(
            [node, str(ROOT / 'experiments/scripts/verify_caregiver_memory_workflow.js')],
            cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace',
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_composer_replaces_obsolete_panels(self):
        page = (ROOT / 'web/caregiver_chat.html').read_text(encoding='utf-8')
        for obsolete in ('id="agentToggle"', 'id="nursingRecordCategory"', 'id="trustedCareWorkflow"'):
            self.assertNotIn(obsolete, page)
        self.assertIn('id="memoryAction"', page)
        self.assertIn('js/caregiver-memory-workflow.js', page)
        launcher = (ROOT / 'web/role_selection.html').read_text(encoding='utf-8')
        self.assertNotIn('受控扩展能力', launcher)


if __name__ == '__main__':
    unittest.main()
