"""Create a new prerelease only when the checked draft matches the tested files."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.request import Request, build_opener, HTTPRedirectHandler

from restore import SOURCE, verify, digest

REPO = 'lovegavin/Operon'
TARGET = '95381f930031a5ae63263faec51921f873340fab'
TAG = 'mvp-v1.0.0-build.2026122708'
OBJECT = '87cfcad27f71ffbf3ec7304fee79b72a6efaaf73'
TITLE = 'Operon MVP 1.0.0 · Build 2026122708 · Windows & Linux x64'
REF = 'refs/tags/' + TAG


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def api(path, data=None):
    cmd = ['gh', 'api', 'repos/' + REPO + '/' + path]
    if data is not None:
        cmd.extend(['-X', 'POST' if path == 'releases' else 'PATCH', '--input', '-'])
    return json.loads(subprocess.check_output(cmd, input=json.dumps(data).encode() if data else None))


def inspect_release(obj, identity, draft):
    assert obj['id'] == identity and obj['tag_name'] == TAG and obj['target_commitish'] == TARGET
    assert obj['prerelease'] is True and obj['draft'] is draft and obj['name'] == TITLE


def uploaded(obj, expected, folder):
    assets = obj['assets']
    assert len(assets) == len(expected) == 12 and {a['name'] for a in assets} == expected.keys()
    for a in assets:
        name = a['name']
        assert a['state'] == 'uploaded' and a['size'] == (folder / name).stat().st_size
        assert a['digest'] == 'sha256:' + expected[name], name


class SameOriginOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('Unexpected upload redirect')


def publish(folder):
    assert os.environ['GITHUB_REPOSITORY'] == REPO and os.environ['GITHUB_EVENT_NAME'] == 'push'
    assert os.environ['GITHUB_REF'] == 'refs/heads/delivery/mvp-2026122708'
    assert git('rev-parse', 'HEAD') == os.environ['GITHUB_SHA']
    assert git('rev-parse', 'HEAD^') == TARGET
    assert not git('ls-remote', 'origin', REF)
    assert not any(obj['tag_name'] == TAG for obj in api('releases?per_page=100'))
    expected = verify(folder)
    assert digest(SOURCE / 'tag.object') == 'ad59c88ed55027d1b5b08c3f1e434a88a72c0c6000a77893f562973246b8595c'
    assert git('hash-object', '-t', 'tag', '-w', str(SOURCE / 'tag.object')) == OBJECT
    assert git('rev-parse', OBJECT + '^{commit}') == TARGET
    draft = api('releases', dict(tag_name=TAG, target_commitish=TARGET, name=TITLE, draft=True, prerelease=True,
                                 generate_release_notes=False, make_latest='false'))
    identity = draft['id']
    assert type(identity) is int and not draft['assets']
    inspect_release(draft, identity, True)
    path = 'releases/' + str(identity)
    print('Draft', identity, flush=True)
    uploader = build_opener(SameOriginOnly())
    for name in sorted(expected):
        url = 'https://uploads.github.com/repos/' + REPO + '/' + path + '/assets?name=' + name
        payload = (folder / name).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == expected[name]
        req = Request(url, data=payload, method='POST', headers={
            'Content-Type': 'application/octet-stream', 'Authorization': 'Bearer ' + os.environ['GH_TOKEN'],
            'Accept': 'application/vnd.github+json'})
        with uploader.open(req, timeout=300) as response:
            item = json.load(response)
        assert item['name'] == name and item['state'] == 'uploaded' and item['size'] == len(payload)
        assert item['digest'] == 'sha256:' + expected[name]
        print('Verified upload', name, expected[name], flush=True)
    state = api(path)
    inspect_release(state, identity, True)
    uploaded(state, expected, folder)
    with tempfile.TemporaryDirectory() as tmp:
        for asset in state['assets']:
            with (Path(tmp) / asset['name']).open('xb') as out:
                subprocess.run(['gh', 'api', 'repos/' + REPO + '/releases/assets/' + str(asset['id']),
                                '-H', 'Accept: application/octet-stream'], stdout=out, check=True)
        assert verify(Path(tmp)) == expected
    assert not git('ls-remote', 'origin', REF)
    git('update-ref', REF, OBJECT, '0' * 40)
    git('push', 'origin', REF + ':' + REF)
    assert git('ls-remote', 'origin', REF) == OBJECT + '\t' + REF
    assert git('ls-remote', 'origin', REF + '^{}') == TARGET + '\t' + REF + '^{}'
    state = api(path)
    inspect_release(state, identity, True)
    uploaded(state, expected, folder)
    result = api(path, dict(draft=False, prerelease=True, make_latest='false'))
    inspect_release(result, identity, False)
    uploaded(result, expected, folder)
    print(json.dumps(dict(url=result['html_url'], release_id=identity, files=len(expected), target=TARGET)))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Checks must be enabled')
    publish(Path(os.environ['RUNNER_TEMP']) / 'verified')

