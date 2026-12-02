#!/usr/bin/env python3
"""Repository checks without Fusion, Studio, account data or physical printers."""
import argparse
import ast
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def files(root):
    run = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others',
                          '--exclude-standard'], capture_output=True, check=True)
    return sorted(set(p for p in run.stdout.decode().split('\0') if p and (root / p).is_file()))


def static_checks(root, names):
    errors = []
    for name in names:
        path = root / name
        if path.suffix == '.py' or name in {'cli/cad360', 'cli/f360', 'cli/b360'}:
            try:
                ast.parse(path.read_text(), filename=name, feature_version=(3, 9))
            except (SyntaxError, UnicodeError):
                errors.append(name + ': invalid Python 3.9 syntax')
        if path.suffix != '.md':
            continue
        for target in re.findall(r'\]\(([^\s)]+)(?:\s+"[^"]*")?\)', path.read_text()):
            url = urlsplit(target)
            if url.scheme or url.netloc or not url.path:
                continue
            dest = (path.parent / unquote(url.path)).resolve()
            try:
                dest.relative_to(root.resolve())
            except ValueError:
                errors.append(name + ': documentation link outside repository')
                continue
            if not dest.is_file():
                errors.append(name + ': missing local documentation target')
    for skill_name in ('cad360', 'fusion360'):
        skill = root / 'skill' / skill_name / 'SKILL.md'
        name = skill.relative_to(root).as_posix()
        if not skill.is_file():
            errors.append(name + ': missing skill')
            continue
        parts = skill.read_text().split('---', 2)
        if len(parts) != 3 or parts[0].strip():
            errors.append(name + ': missing frontmatter')
        else:
            metadata = dict(re.findall(r'^([a-z_]+):\s*(.+)$', parts[1], re.M))
            if (metadata.get('name') != skill_name or not metadata.get('description', '').strip()
                    or len(metadata.get('description', '')) > 1024):
                errors.append(name + ': invalid skill metadata')
    for name in ('install.sh', '.githooks/pre-commit', '.githooks/commit-msg'):
        if (root / name).is_file():
            run = subprocess.run(['bash', '-n', str(root / name)], capture_output=True)
            if run.returncode:
                errors.append(name + ': invalid shell syntax')
    return errors


def install_smoke(root, names):
    if sys.platform != 'darwin':
        return 'skipped: native installer requires macOS'
    with tempfile.TemporaryDirectory(prefix='fusionbridge-clean-install-') as work:
        base = Path(work).resolve()
        checkout, user = base / 'clean checkout', base / 'test user'
        for name in names:
            dst = checkout / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, dst)
        command = ['bash', str(checkout / 'install.sh'), '--home', str(user),
                   '--fusion-addins', str(base / 'test AddIns'), '--agent', 'both']
        run = subprocess.run(command, cwd=checkout, capture_output=True)
        if run.returncode:
            raise ValueError('clean-copy installation failed')
        for cli in ('cad360', 'f360', 'b360'):
            run = subprocess.run([sys.executable, str(user / '.local/bin' / cli), '--help'],
                                 capture_output=True)
            if run.returncode:
                raise ValueError('installed CLI help failed')
        if not (user / '.agents/skills/fusion360/reference/bambu.md').is_file():
            raise ValueError('installed skill references missing')
        if not (user / '.agents/skills/cad360/SKILL.md').is_file():
            raise ValueError('installed default CAD skill missing')
        run = subprocess.run(['bash', str(checkout / 'install.sh'), '--home', str(user), '--uninstall'],
                             cwd=checkout, capture_output=True)
        if run.returncode or any((user / '.local/bin' / cli).is_symlink()
                                 for cli in ('cad360', 'f360', 'b360')):
            raise ValueError('clean-copy uninstall failed')
    return 'passed'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skip-tests', action='store_true', help='only static checks and clean-copy installer')
    args = parser.parse_args(argv)
    try:
        names = files(ROOT)
        errors = static_checks(ROOT, names)
        if errors:
            for error in errors:
                print(error)
            return 1
        print('Python/shell syntax, local links and skill metadata: PASS', flush=True)
        if not args.skip_tests:
            run = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'], cwd=ROOT)
            if run.returncode:
                return 1
        print('Clean-copy installer: ' + install_smoke(ROOT, names))
    except (OSError, ValueError, subprocess.SubprocessError):
        print('Repository checks could not complete; inspect local configuration.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
