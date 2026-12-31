"""A stalled transfer must resume instead of failing the whole update."""

from __future__ import annotations

import hashlib
import time

import pytest

from operonsi.github_release import Asset, Client, Offline


class _Response:
    def __init__(self, blocks, *, fail_on_exhaustion=False, status=200):
        self.status = status
        self._blocks = list(blocks)
        self._fail = fail_on_exhaustion
        self.closed = False

    def read(self, size=-1):
        if self._blocks:
            block = self._blocks.pop(0)
            if isinstance(block, BaseException):
                raise block
            return block
        if self._fail:
            raise TimeoutError('The read operation timed out')
        return b""

    def close(self):
        self.closed = True


class _Opener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        if not self.responses:
            raise TimeoutError('no response queued')
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def _payload():
    return b'0123456789' * 40


def _asset(payload):
    return Asset(
        name='OperonSI-Setup-5.12.47.exe',
        url='https://github.com/operonsi/operonsi-studio/releases/download/v1/OperonSI-Setup-5.12.47.exe',
        size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
    )


@pytest.fixture()
def quiet_sleep(monkeypatch):
    monkeypatch.setattr(time, 'sleep', lambda seconds: None)


def test_a_stalled_transfer_resumes_from_the_partial_file(tmp_path, quiet_sleep):
    payload = _payload()
    first = _Response([payload[:100]], fail_on_exhaustion=True)
    second = _Response([payload[100:]], status=206)
    opener = _Opener([first, second])
    client = Client('operonsi/operonsi-studio', opener=opener, offline=False)
    destination = tmp_path / 'setup.exe'
    result = client.download(_asset(payload), destination)
    assert result == destination
    assert destination.read_bytes() == payload
    assert len(opener.requests) == 2
    assert opener.requests[0].get_header('Range') is None
    assert opener.requests[1].get_header('Range') == 'bytes=100-'


def test_a_transfer_that_never_recovers_keeps_the_partial_file(tmp_path, quiet_sleep):
    payload = _payload()
    responses = [_Response([payload[:64]], fail_on_exhaustion=True) for _ in range(4)]
    opener = _Opener(responses)
    client = Client('operonsi/operonsi-studio', opener=opener, offline=False)
    destination = tmp_path / 'setup.exe'
    with pytest.raises(Offline) as raised:
        client.download(_asset(payload), destination)
    assert 'stopped sending data' in str(raised.value)
    part = destination.with_name(destination.name + '.part')
    assert part.is_file()
    assert len(part.read_bytes()) == 64
    assert not destination.exists()
