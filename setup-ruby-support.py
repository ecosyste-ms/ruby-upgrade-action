#!/usr/bin/env python3
import json
import os
import re
import urllib.error
import sys
import urllib.request
from functools import lru_cache
from pathlib import Path

API_URL = 'https://api.github.com/repos/ruby/setup-ruby'
RAW_URL = 'https://raw.githubusercontent.com/ruby/setup-ruby'
RELEASE_TAG = re.compile(r'\Av(\d+)\.(\d+)\.(\d+)\Z')
PINNED_USES = re.compile(
    r'^(?P<prefix>\s*(?:-\s*)?uses:\s*["\']?ruby/setup-ruby@)'
    r'(?P<sha>[0-9a-f]{40})'
    r'(?P<quote>["\']?)'
    r'(?P<trailing>[^\r\n]*)$',
    re.IGNORECASE,
)
VERSION_COMMENT = re.compile(r'(#\s*)v?\d+\.\d+\.\d+', re.IGNORECASE)


def fetch_url(url, headers=None):
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode('utf-8')


def github_json(url):
    headers = {
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'econsyste-ms-ruby-upgrade-action',
    }
    token = os.environ.get('GH_TOKEN')
    if token:
        headers['Authorization'] = f'Bearer {token}'
    return json.loads(fetch_url(url, headers))


def fetch_release_tags():
    tags = []
    page = 1
    while True:
        results = github_json(f'{API_URL}/tags?per_page=100&page={page}')
        for result in results:
            match = RELEASE_TAG.match(result.get('name', ''))
            if match:
                tags.append({
                    'name': result['name'],
                    'sha': result['commit']['sha'],
                    'version': tuple(int(part) for part in match.groups()),
                })
        if len(results) < 100:
            break
        page += 1
    return sorted(tags, key=lambda tag: tag['version'])


@lru_cache(maxsize=None)
def ruby_versions(reference):
    url = f'{RAW_URL}/{reference}/ruby-builder-versions.json'
    return json.loads(fetch_url(url)).get('ruby', [])


def supports_ruby(reference, target):
    try:
        return target in ruby_versions(reference)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise
    except json.JSONDecodeError:
        return False


def earliest_supporting_release(target):
    # CRuby entries in ruby-builder-versions.json are cumulative, so the
    # first supporting release can be found without downloading every tag.
    tags = fetch_release_tags()
    if not tags or not supports_ruby(tags[-1]['name'], target):
        return None

    low = 0
    high = len(tags) - 1
    while low < high:
        middle = (low + high) // 2
        if supports_ruby(tags[middle]['name'], target):
            high = middle
        else:
            low = middle + 1
    return tags[low]


def update_workflow(path, target, release):
    original = path.read_text(encoding='utf-8')
    lines = original.splitlines(keepends=True)
    changed = False
    updated_lines = []

    for line in lines:
        ending = ''
        body = line
        if body.endswith('\r\n'):
            body, ending = body[:-2], '\r\n'
        elif body.endswith('\n'):
            body, ending = body[:-1], '\n'

        match = PINNED_USES.match(body)
        if match and not supports_ruby(match.group('sha'), target):
            trailing = VERSION_COMMENT.sub(rf'\g<1>{release["name"]}', match.group('trailing'), count=1)
            body = ''.join((
                match.group('prefix'),
                release['sha'],
                match.group('quote'),
                trailing,
            ))
            changed = True
        updated_lines.append(body + ending)

    if changed:
        path.write_text(''.join(updated_lines), encoding='utf-8')
    return changed


def update_workflows(target, release):
    workflows = Path('.github/workflows')
    if not workflows.is_dir():
        return False

    changed = False
    for pattern in ('*.yml', '*.yaml'):
        for path in sorted(workflows.glob(pattern)):
            if path.is_file():
                changed = update_workflow(path, target, release) or changed
    return changed


def write_output(name, value):
    output = os.environ.get('GITHUB_OUTPUT')
    if output:
        with open(output, 'a', encoding='utf-8') as file:
            file.write(f'{name}={value}\n')


def main():
    target = os.environ.get('TARGET_RUBY_VERSION')
    if not target:
        print('TARGET_RUBY_VERSION is not set', file=sys.stderr)
        return 1

    release = earliest_supporting_release(target)
    if release is None:
        write_output('supported', 'false')
        write_output('workflow_changes', 'false')
        print(f'ruby/setup-ruby does not support Ruby {target} yet; skipping upgrade')
        return 0

    write_output('supported', 'true')
    write_output('setup_ruby_release', release['name'])
    write_output('setup_ruby_sha', release['sha'])
    changed = update_workflows(target, release)
    write_output('workflow_changes', str(changed).lower())
    print(f'Using {release["name"]} as the earliest ruby/setup-ruby release supporting Ruby {target}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
