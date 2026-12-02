#!/usr/bin/env python3
"""Audit exact Git snapshots; output locations/categories, never matched secret values."""
import argparse
import json
from pathlib import PurePosixPath
import re
import subprocess
import sys

MAX_BYTES = 2 * 1024 * 1024
EMAIL = re.compile(r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b', re.I)
NOREPLY = re.compile(r'^[A-Z0-9_.+\-]+@users\.noreply\.github\.com$', re.I)
HOME_PATH = re.compile(r'/(?:Us' r'ers|ho' r'me)/[^/\s\x22\x27]+|[A-Z]:\\Us' r'ers\\[^\\\s]+', re.I)
RULES = {
    'private-key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----'),
    'provider-token': re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-(?:proj-|svcacct-|ant-)?[A-Za-z0-9_-]{24,}|xox[baprs]-[A-Za-z0-9-]{16,}|AIza[A-Za-z0-9_-]{30,}|(?:AKIA|ASIA)[A-Z0-9]{16})\b'),
    'session-token': re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b'),
    'home-path': HOME_PATH,
    'credential-url': re.compile(r'https?://[^\s/@]+:[^\s/@]+@', re.I),
    'private-network-address': re.compile(r'\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b'),
}
LITERAL = re.compile(r'''\b(?:password|passwd|api[_-]?key|access[_-]?code|access[_-]?token|auth[_-]?token|token|secret|ssid|printer[_-]?id|device[_-]?id|serial[_-]?number)\b["']?\s*[:=]\s*(["'])([^"'\r\n]{6,})\1''', re.I)
PLACEHOLDER = re.compile(r'^(?:YOUR_[A-Z0-9_]+|EXAMPLE_[A-Z0-9_]+|<[^<>]+>|REDACTED)$')
PRIVATE_PARTS = {'outputs', 'jobs', 'shots', 'export', 'exports', 'private', '.fusion-bridge'}
PRIVATE_SUFFIXES = {'.stl', '.3mf', '.f3d', '.f3z', '.step', '.stp', '.gcode', '.png',
                    '.jpg', '.jpeg', '.heic', '.log', '.bak', '.pem', '.key', '.p12', '.pfx'}


class AuditError(Exception):
    pass


def git(root, *args):
    run = subprocess.run(['git', '-C', str(root), *args], capture_output=True)
    if run.returncode:
        raise AuditError('git-operation-failed')  # Git stderr can contain private input.
    return run.stdout


def public_email(value, allowed=()):
    domain = value.rsplit('@', 1)[-1].lower()
    return bool(metadata_email(value, allowed)
                or domain in {'example.com', 'example.org', 'example.net'} or domain.endswith('.invalid'))


def metadata_email(value, allowed=()):
    return bool(NOREPLY.fullmatch(value) or value == 'noreply@github.com' or value in allowed)


def safe_path(value):
    value = HOME_PATH.sub('<redacted-path>', value)
    value = EMAIL.sub('<redacted-email>', value)
    for pattern in RULES.values():
        value = pattern.sub('<redacted>', value)
    return ''.join(c if c.isprintable() else '?' for c in value)


def inspect_content(path, data, allowed=()):
    """Return only line numbers and category identifiers, never source snippets."""
    findings = []
    p = PurePosixPath(path)
    for category, pattern in RULES.items():
        if pattern.search(path):
            findings.append({'line': 0, 'category': 'filename-' + category})
    if any(not public_email(m.group(), allowed) for m in EMAIL.finditer(path)):
        findings.append({'line': 0, 'category': 'filename-personal-email'})
    if (set(p.parts) & PRIVATE_PARTS or p.suffix.lower() in PRIVATE_SUFFIXES
            or p.name in {'connection.json', 'credentials.json', 'TODO.local.md'}
            or p.name.endswith('.local.json')
            or (p.name.startswith('.env') and p.name != '.env.example')):
        findings.append({'line': 0, 'category': 'private-or-generated-file'})
    if len(data) > MAX_BYTES:
        findings.append({'line': 0, 'category': 'oversized-file-needs-review'})
        return findings
    try:
        text = data.decode('utf-8')
        if '\0' in text:
            raise ValueError()
    except (UnicodeError, ValueError):
        findings.append({'line': 0, 'category': 'binary-file-needs-review'})
        return findings
    for number, line in enumerate(text.splitlines(), 1):
        categories = {name for name, pattern in RULES.items() if pattern.search(line)}
        if any(not public_email(m.group(), allowed) for m in EMAIL.finditer(line)):
            categories.add('personal-email')
        if any(not PLACEHOLDER.fullmatch(m.group(2)) for m in LITERAL.finditer(line)):
            categories.add('credential-literal')
        findings.extend({'line': number, 'category': c} for c in sorted(categories))
    return findings


def audit(root, revision=None, history=None, allowed=()):
    root = git(root, 'rev-parse', '--show-toplevel').decode().strip()
    findings, seen = [], set()
    commits = []
    snapshots = []
    if revision or history:
        commits = (git(root, 'rev-list', history).decode().splitlines() if history
                   else [git(root, 'rev-parse', '--verify', revision + '^{commit}').decode().strip()])
        if not commits:
            raise AuditError('empty-revision-range')
        for commit in commits:
            snapshots.append((commit, git(root, 'ls-tree', '-r', '-z', commit)))
            emails = git(root, 'show', '-s', '--format=%ae%n%ce', commit).decode().splitlines()
            for role, email in zip(('author', 'committer'), emails):
                if not metadata_email(email, allowed):
                    findings.append({'path': '<metadata>', 'line': 0,
                                     'category': role + '-email', 'commit': commit})
            for finding in inspect_content('<commit-message>', git(root, 'show', '-s', '--format=%B', commit), allowed):
                findings.append(dict(finding, path='<commit-message>', commit=commit))
    else:
        snapshots = [(None, git(root, 'ls-files', '--stage', '-z'))]
        for role in ('AUTHOR', 'COMMITTER'):
            try:
                ident = git(root, 'var', 'GIT_' + role + '_IDENT').decode()
                email = re.search(r'<([^<>]+)>\s+\d+\s+[+-]\d+', ident)
                if not email or not metadata_email(email.group(1), allowed):
                    raise AuditError('invalid-identity')
            except AuditError:
                findings.append({'path': '<metadata>', 'line': 0,
                                 'category': role.lower() + '-email'})
    count = 0
    for commit, entries in snapshots:
        for entry in entries.split(b'\0'):
            if not entry:
                continue
            info, raw_path = entry.split(b'\t', 1)
            path = raw_path.decode('utf-8', errors='replace')
            mode, second, third = info.decode().split()
            sha = third if commit else second
            key = (path, mode, sha)
            if key in seen:
                continue
            seen.add(key)
            location = {'path': safe_path(path)}
            if commit:
                location['commit'] = commit
            if mode not in {'100644', '100755'} or (not commit and third != '0'):
                findings.append(dict(location, line=0, category='unsupported-mode-or-conflict'))
                continue
            count += 1
            size = int(git(root, 'cat-file', '-s', sha))
            if size > MAX_BYTES:
                findings.append(dict(location, line=0, category='oversized-file-needs-review'))
                continue
            data = git(root, 'cat-file', 'blob', sha)
            for finding in inspect_content(path, data, allowed):
                findings.append(dict(location, **finding))
    return {'ok': not findings, 'files_checked': count, 'commits_checked': len(commits),
            'findings': findings}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument('--staged', action='store_true', help='audit the entire index (default), plus effective Git identities')
    scope.add_argument('--revision', metavar='REF', help='audit a committed tree and its author/committer')
    scope.add_argument('--history', metavar='REV_RANGE', help='audit every reachable commit/tree in this revision range')
    parser.add_argument('--repo', default='.', help='repository to audit')
    parser.add_argument('--allow-email', action='append', default=[], help='explicit public attribution email exception; review before using')
    parser.add_argument('--json', action='store_true', help='machine-readable result without source snippets')
    parser.add_argument('--message-file', help='also audit a pending commit message (commit-msg hook)')
    args = parser.parse_args(argv)
    try:
        report = audit(args.repo, args.revision, args.history, args.allow_email)
        if args.message_file:
            from pathlib import Path
            report['findings'].extend(dict(item, path='<commit-message>') for item in
                                      inspect_content('<commit-message>', Path(args.message_file).read_bytes(), args.allow_email))
            report['ok'] = not report['findings']
        code = 0 if report['ok'] else 1
    except (AuditError, ValueError, OSError, UnicodeError):
        report = {'ok': False, 'files_checked': 0, 'commits_checked': 0,
                  'findings': [{'path': '<audit>', 'line': 0, 'category': 'audit-could-not-complete'}]}
        code = 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print('Privacy audit: %s (%d files, %d commits)' % (
            'PASS' if report['ok'] else 'FAIL', report['files_checked'], report['commits_checked']))
        for item in report['findings']:
            print('%s:%d: %s' % (item['path'], item['line'], item['category']))
    return code


if __name__ == '__main__':
    sys.exit(main())
