import importlib.util
from pathlib import Path
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('repo_checks', REPO / 'scripts/check.py')
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)


class RepositoryCheckTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix='repo-checks-')
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name).resolve()
        for name in ('cad360', 'fusion360'):
            skill = self.root / 'skill' / name / 'SKILL.md'
            skill.parent.mkdir(parents=True)
            skill.write_text('---\nname: ' + name + '\ndescription: Synthetic fixture\n---\n')

    def test_detects_python_incompatible_with_minimum_version(self):
        (self.root / 'bad.py').write_text('match value:\n    case 1: pass\n')
        self.assertTrue(checks.static_checks(self.root, ['bad.py']))

    def test_broken_relative_link_is_rejected(self):
        (self.root / 'README.md').write_text('[missing](docs/missing.md)')
        self.assertTrue(checks.static_checks(self.root, ['README.md']))

    def test_valid_relative_link_and_skill_are_accepted(self):
        (self.root / 'README.md').write_text('[skill](skill/fusion360/SKILL.md)')
        self.assertEqual(checks.static_checks(self.root, ['README.md']), [])

    def test_invalid_skill_frontmatter_fails(self):
        (self.root / 'skill/fusion360/SKILL.md').write_text('missing metadata')
        self.assertTrue(checks.static_checks(self.root, []))


if __name__ == '__main__':
    unittest.main()
