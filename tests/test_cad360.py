"""CAD routing with synthetic executables; no native CAD or account access."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CLI = Path(__file__).resolve().parents[1] / 'cli/cad360'
loader = importlib.machinery.SourceFileLoader('cad360_client', str(CLI))
spec = importlib.util.spec_from_loader(loader.name, loader)
cad = importlib.util.module_from_spec(spec)
loader.exec_module(cad)


class CadTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix='cad360-test-')
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.fake = self.root / 'SolidCraft with spaces.app/Contents/MacOS/solidcraft-cli'
        self.fake.parent.mkdir(parents=True)
        self.fake.write_text('#!' + sys.executable + '\nimport json, sys\n'
                             'if sys.argv[1:] == ["--version"]: print("solidcraft-cli synthetic")\n'
                             'elif sys.argv[1:] == ["mcp"]: sys.stdout.write(sys.stdin.read())\n'
                             'else: print(json.dumps(sys.argv[1:])); sys.exit(7)\n')
        self.fake.chmod(0o755)

    def call(self, *args, input=None, selected=None):
        env = dict(os.environ, SOLIDCRAFT_CLI=str(selected or self.fake))
        return subprocess.run([sys.executable, str(CLI), *args], env=env, input=input,
                              capture_output=True, text=True)

    def test_solidcraft_is_default_and_native_arguments_and_exit_are_preserved(self):
        args = ['run', 'a script.json', '--out', 'part.3mf', '--param-check', 'strict']
        result = self.call(*args)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(json.loads(result.stdout), args)

    def test_app_override_and_native_help_are_forwarded(self):
        result = self.call('--solidcraft', str(self.fake.parents[2]), 'run', '--help',
                           selected=self.root / 'absent')
        self.assertEqual(json.loads(result.stdout), ['run', '--help'])

    def test_mcp_stdio_is_not_wrapped_or_logged(self):
        packet = '{"jsonrpc":"2.0","id":1}\n'
        result = self.call('mcp', input=packet)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, packet)
        self.assertEqual(result.stderr, '')

    def test_missing_explicit_cli_does_not_fall_back_to_fusion_or_another_install(self):
        result = self.call('doctor', selected=self.root / 'absent')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)['backend'], 'solidcraft')
        self.assertIn('Selected SolidCraft CLI', result.stderr)

    def test_doctor_only_checks_cli_availability(self):
        result = self.call('doctor')
        data = json.loads(result.stdout)
        self.assertTrue(data['ok'])
        self.assertEqual(data['version'], 'solidcraft-cli synthetic')

    def test_fusion_route_preserves_original_client_and_document_guard(self):
        args = ['--document-id', 'synthetic-document', 'params', '--set', 'wall', '2 mm']
        with patch.object(cad.os, 'execv', side_effect=SystemExit(0)) as execute:
            with self.assertRaises(SystemExit):
                cad.main(['--backend', 'fusion'] + args)
        executable, command = execute.call_args.args
        self.assertEqual(executable, sys.executable)
        self.assertEqual(Path(command[1]), CLI.with_name('f360'))
        self.assertEqual(command[2:], args)

    def test_fusion_doctor_is_the_existing_ping(self):
        with patch.object(cad.os, 'execv', side_effect=SystemExit(0)) as execute:
            with self.assertRaises(SystemExit):
                cad.main(['--backend=fusion', 'doctor'])
        self.assertEqual(execute.call_args.args[1][2:], ['ping'])

    def test_help_does_not_require_cad_installation(self):
        result = self.call('--help', selected=self.root / 'absent')
        self.assertEqual(result.returncode, 0)
        self.assertIn('default: solidcraft', result.stdout)

    def test_unknown_backend_is_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            cad.main(['--backend', 'unknown', 'run'])
        self.assertEqual(raised.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
