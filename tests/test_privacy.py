"""Synthetic repositories prove snapshot semantics and redacted diagnostics."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('privacy', REPO / 'scripts/check_privacy.py')
privacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(privacy)


class PrivacyTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix='privacy-fixture-')
        self.addCleanup(self.work.cleanup)
        self.repo = Path(self.work.name)
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(('GIT_AUTHOR_', 'GIT_COMMITTER_'))}
        self.git('init', '--initial-branch=main')
        self.git('config', 'user.name', 'Synthetic contributor')
        self.git('config', 'user.email', 'fixture@users.noreply.github.com')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('config', 'core.hooksPath', '/dev/null')
        self.secret = 'gh' + 'p_' + 'A1b2' * 10

    def git(self, *args):
        run = subprocess.run(['git', '-C', str(self.repo), *args], env=self.env, capture_output=True)
        self.assertEqual(run.returncode, 0, 'fixture git operation failed')
        return run.stdout.decode().strip()

    def stage(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git('add', '--', name)
        return path

    def command(self, *args):
        run = subprocess.run([__import__('sys').executable, str(REPO / 'scripts/check_privacy.py'),
                              '--repo', str(self.repo), '--json', *args],
                             env=self.env, capture_output=True, text=True)
        return run.returncode, json.loads(run.stdout), run.stdout + run.stderr

    def test_clean_snapshot_allows_loopback_and_reserved_examples(self):
        self.stage('src.py', 'host = "127.0.0.1"\ncontact = "example@example.invalid"\n')
        code, result, _ = self.command()
        self.assertEqual(code, 0)
        self.assertEqual(result['files_checked'], 1)

    def test_reads_staged_blob_even_when_working_copy_is_clean(self):
        path = self.stage('src.py', self.secret)
        path.write_text('clean working copy')
        code, result, output = self.command()
        self.assertEqual(code, 1)
        self.assertIn('provider-token', {item['category'] for item in result['findings']})
        self.assertNotIn(self.secret, output)

    def test_unstaged_secret_is_not_misreported_as_staged(self):
        path = self.stage('src.py', 'clean staged content')
        path.write_text(self.secret)
        self.assertEqual(self.command()[0], 0)

    def test_subdirectory_invocation_still_checks_the_whole_repository(self):
        self.stage('root.txt', self.secret)
        self.stage('nested/clean.txt', 'clean')
        code, result, _ = self.command('--repo', str(self.repo / 'nested'))
        self.assertEqual(code, 1)
        self.assertEqual(result['files_checked'], 2)
        self.assertIn('root.txt', {x['path'] for x in result['findings']})

    def test_personal_identity_is_rejected_without_echoing_value(self):
        address = 'private' + '@' + 'company.invalid'
        self.git('config', 'user.email', address)
        self.stage('src.py', 'clean')
        code, result, output = self.command()
        self.assertEqual(code, 1)
        self.assertEqual({x['category'] for x in result['findings']}, {'author-email', 'committer-email'})
        self.assertNotIn(address, output)
        self.assertEqual(self.command('--allow-email', address)[0], 0)

    def test_private_paths_binary_and_generated_outputs_are_blocked(self):
        private_path = '/' + 'Users' + '/fixture/model'
        self.stage('code.py', private_path)
        self.stage('assets/image.bin', b'\0\xff')
        self.stage('outputs/job.json', '{}')
        code, result, output = self.command()
        self.assertEqual(code, 1)
        categories = {item['category'] for item in result['findings']}
        self.assertTrue({'home-path', 'binary-file-needs-review', 'private-or-generated-file'} <= categories)
        self.assertNotIn(private_path, output)

    def test_git_history_detects_secret_removed_from_current_tree(self):
        self.stage('src.py', self.secret)
        self.git('commit', '-m', 'synthetic first commit')
        self.stage('src.py', 'clean')
        self.git('commit', '-m', 'synthetic cleanup')
        self.assertEqual(self.command('--revision', 'HEAD')[0], 0)
        code, result, output = self.command('--history', 'HEAD')
        self.assertEqual(code, 1)
        self.assertEqual(result['commits_checked'], 2)
        self.assertNotIn(self.secret, output)

    def test_history_audits_commit_messages_and_old_identities(self):
        self.stage('src.py', 'clean')
        self.git('config', 'user.email', 'private' + '@' + 'company.invalid')
        self.git('commit', '-m', self.secret)
        code, result, output = self.command('--history', 'HEAD')
        self.assertEqual(code, 1)
        self.assertIn('<commit-message>', {x['path'] for x in result['findings']})
        self.assertNotIn(self.secret, output)

    def test_pending_commit_message_is_audited(self):
        self.stage('src.py', 'clean')
        message = self.repo / '.git/COMMIT_EDITMSG'
        message.write_text(self.secret)
        code, result, output = self.command('--message-file', str(message))
        self.assertEqual(code, 1)
        self.assertEqual(result['findings'][0]['path'], '<commit-message>')
        self.assertNotIn(self.secret, output)

    def test_sensitive_filenames_are_redacted_in_diagnostics(self):
        self.stage(self.secret + '.py', 'clean content')
        code, _, output = self.command()
        self.assertEqual(code, 1)
        self.assertNotIn(self.secret, output)

    def test_source_email_exception_is_explicit(self):
        address = 'public-attribution' + '@' + 'project.invalid'
        self.stage('attribution.txt', address)
        self.assertEqual(self.command()[0], 0)  # reserved fixture domain
        self.stage('attribution.txt', address.replace('invalid', 'dev'))
        self.assertEqual(self.command()[0], 1)
        self.assertEqual(self.command('--allow-email', address.replace('invalid', 'dev'))[0], 0)

    def test_private_network_and_oversized_inputs_need_review(self):
        self.stage('network.txt', '.'.join(['192', '168', '23', '45']))
        self.stage('large.txt', b'x' * (privacy.MAX_BYTES + 1))
        code, result, _ = self.command()
        self.assertEqual(code, 1)
        self.assertTrue({'private-network-address', 'oversized-file-needs-review'}
                        <= {item['category'] for item in result['findings']})

    def test_provider_private_key_and_literal_credentials(self):
        literals = [self.secret, '-----BEGIN ' + 'PRIVATE KEY-----',
                    'pass' + 'word = "' + 'synthetic-value' + '"',
                    'http' + 's://fixture:synthetic@host.invalid/path']
        for index, content in enumerate(literals):
            self.stage('fixture%d.txt' % index, content)
        code, result, output = self.command()
        self.assertEqual(code, 1)
        self.assertTrue({'provider-token', 'private-key', 'credential-literal', 'credential-url'}
                        <= {x['category'] for x in result['findings']})
        for value in literals:
            self.assertNotIn(value, output)

    def test_symlinks_and_invalid_revision_fail_closed(self):
        (self.repo / 'link').symlink_to('missing')
        self.git('add', '--', 'link')
        self.assertEqual(self.command()[0], 1)
        code, result, _ = self.command('--revision', 'missing-ref')
        self.assertEqual(code, 2)
        self.assertFalse(result['ok'])

    def test_public_noreply_attribution_and_obvious_placeholders_are_allowed(self):
        self.stage('example.txt', 'contact=fixture@users.noreply.github.com\napi_key="YOUR_API_KEY"')
        self.git('config', 'user.email', 'noreply@github.com')
        self.assertEqual(self.command()[0], 0)

    def test_deleted_staged_file_does_not_reintroduce_content(self):
        self.stage('src.py', 'clean')
        self.git('commit', '-m', 'synthetic')
        self.git('rm', '--', 'src.py')
        self.assertEqual(self.command()[0], 0)

    def enable_fixture_hooks(self):
        scripts = self.repo / 'scripts'
        scripts.mkdir()
        shutil.copy2(REPO / 'scripts/check_privacy.py', scripts / 'check_privacy.py')
        self.git('add', '--', 'scripts/check_privacy.py')
        self.git('config', 'core.hooksPath', str(REPO / '.githooks'))

    def test_opt_in_pre_commit_hook_blocks_staged_secret(self):
        self.enable_fixture_hooks()
        self.stage('src.py', 'clean')
        self.git('commit', '-m', 'synthetic clean commit')
        self.stage('src.py', self.secret)
        run = subprocess.run(['git', '-C', str(self.repo), 'commit', '-m', 'synthetic'],
                             env=self.env, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn(self.secret, run.stdout + run.stderr)
        self.assertEqual(self.git('rev-list', '--count', 'HEAD'), '1')

    def test_opt_in_commit_message_hook_blocks_secret_message(self):
        self.enable_fixture_hooks()
        self.stage('src.py', 'clean')
        run = subprocess.run(['git', '-C', str(self.repo), 'commit', '-m', self.secret],
                             env=self.env, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn(self.secret, run.stdout + run.stderr)
        self.assertIn('provider-token', run.stdout + run.stderr)


if __name__ == '__main__':
    unittest.main()
