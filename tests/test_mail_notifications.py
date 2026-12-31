"""Loopback SMTP and delivery reports for docs/protocol/identity.md."""

from email import policy
from email.parser import BytesParser
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread

import pytest

from operonsi import mail_notifications
from test_personal_mail import letter
from test_workspace_contract_review import site


class _Relay(StreamRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        self.wfile.write(b"220 local SMTP\r\n")
        greeted = False
        for raw in self.rfile:
            verb, _, args = raw.decode("ascii").strip().partition(" ")
            verb = verb.upper()
            if verb == "QUIT":
                self.wfile.write(b"221 bye\r\n")
                return
            if verb in ("HELO", "EHLO"):
                greeted = True
            elif verb == "MAIL" and not greeted:
                self.wfile.write(b"503 HELO required\r\n")
                continue
            elif verb == "RCPT":
                recipient = args.partition("<")[2].partition(">")[0]
                self.server.recipients.append(recipient)
                if recipient in self.server.denied:
                    self.wfile.write(b"550 refused\r\n")
                    continue
            elif verb == "DATA":
                self.wfile.write(b"354 proceed\r\n")
                lines = []
                for line in self.rfile:
                    if line == b".\r\n":
                        break
                    lines.append(line[1:] if line.startswith(b"..") else line)
                self.server.messages.append(BytesParser(policy=policy.default).parsebytes(b"".join(lines)))
            self.wfile.write(b"250 localhost\r\n")


@pytest.fixture
def relay(site, monkeypatch):
    with ThreadingTCPServer(("127.0.0.1", 0), _Relay) as server:
        server.messages, server.recipients, server.denied = [], [], {"probe@refuse.invalid"}
        monkeypatch.setattr(mail_notifications, "_DOMAINS", frozenset({"allow.invalid", "refuse.invalid", "unknown.invalid"}))
        for key, value in {
            "MAIL_PROBES": "probe@allow.invalid,probe@refuse.invalid,skip@else.invalid",
            "SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(server.server_address[1]),
            "SMTP_MODE": "local", "SMTP_FROM": "root@local.invalid", "SMTP_USER": "",
        }.items():
            monkeypatch.setenv("OPERONSI_" + key, value)
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def monitor_once(site):
    class Once:
        stopped = False

        def is_set(self):
            return self.stopped

        def wait(self, seconds):
            assert seconds == 60
            self.stopped = True
    mail_notifications.monitor(site.accounts.data_root, Once())


def bind(site, relay):
    address = "private@allow.invalid"
    assert site.call("mail.bind", address=address)["pending"] == address
    code = relay.messages[-1].get_content().strip().splitlines()[-1]
    assert site.call("mail.verify", code=code)["address"] == address
    assert site.request("mail.verify", code=code).status_code >= 400
    return address


def report(site, mid, address, action="failed", status="5.0.0", *, headers=False):
    folder = site.accounts.data_root / "root" / "mail-reports"
    folder.mkdir(parents=True, exist_ok=True)
    original = "text/rfc822-headers" if headers else "message/rfc822"
    message = f"""From: mailer-daemon@local.invalid
Content-Type: multipart/report; report-type=delivery-status; boundary="report"

--report
Content-Type: text/plain

Delivery status
--report
Content-Type: message/delivery-status

Reporting-MTA: dns; local.invalid

Final-Recipient: rfc822; {address}
Action: {action}
Status: {status}

--report
Content-Type: {original}

Message-ID: {mid}

--report--
"""
    (folder / "report.eml").write_bytes(message.replace("\n", "\r\n").encode())
    monitor_once(site)
    return site.call("mail.settings")["delivery"]


def test_route_probes_send_no_data_and_reports_match_latest_attempt(site, relay):
    monitor_once(site)
    settings = site.call("mail.settings")
    assert settings["relay"] == "available" and settings["checked"] > 0
    assert 0 <= settings["relay_ms"] < 5000
    assert settings["routes"] == {"allow.invalid": "accepted", "refuse.invalid": "rejected",
                                  "unknown.invalid": "unverified"}
    assert sorted(relay.recipients) == ["probe@allow.invalid", "probe@refuse.invalid"]
    assert not relay.messages
    address = bind(site, relay)
    payload = letter(site, "alice", attachments=["~/data/private-name.csv"])
    assert site.upload("private-name.csv", b"secret", auth=site.owner).status_code == 201
    for _ in range(2):
        site.call("mail.send", auth=site.owner, **payload)
        assert site.call("mail.settings")["delivery"] == "accepted"
    assert len(relay.messages) == 3
    old, latest = relay.messages[1:]
    assert latest["To"] == address and latest["Subject"] == "OperonSI"
    assert latest.get_content().strip() == "您收到了一封来自 owner 的站内邮件。"
    assert not latest.is_multipart() and not list(latest.iter_attachments())
    assert "private-name" not in latest.as_string()
    mid = latest["Message-ID"]
    assert report(site, mid, "other@allow.invalid") == "accepted"
    assert report(site, old["Message-ID"], address) == "accepted"
    assert report(site, mid, address, "delayed", "4.2.0") == "accepted"
    assert report(site, mid, address, headers=True) == "bounced"
    assert site.call("mail.settings", auth=site.owner)["delivery"] is None
    site.call("mail.send", auth=site.owner, **payload)
    assert report(site, relay.messages[-1]["Message-ID"], address) == "bounced"
    site.call("mail.unbind")
    site.call("mail.send", auth=site.owner, **payload)
    assert len(relay.messages) == 4
    assert report(site, mid, address) is None
    assert site.call("mail.list", folder="inbox")["total"] == 4


def test_unavailable_or_refusing_relay_keeps_internal_delivery(site, relay, monkeypatch):
    address = bind(site, relay)
    relay.denied.add(address)
    payload = letter(site, "alice")
    site.call("mail.send", auth=site.owner, **payload)
    assert site.call("mail.settings")["delivery"] == "rejected"
    monkeypatch.delenv("OPERONSI_SMTP_HOST")
    site.call("mail.send", auth=site.owner, **payload)
    assert site.call("mail.settings")["delivery"] == "failed"
    monkeypatch.setattr(mail_notifications, "_DOMAINS", frozenset({"refuse.invalid"}))
    site.call("mail.send", auth=site.owner, **payload)
    assert site.call("mail.settings")["delivery"] == "blocked"
    assert len(relay.messages) == 1
    assert site.call("mail.list", folder="inbox")["total"] == 3


def test_relay_health_requires_current_configuration(site, relay, monkeypatch):
    monitor_once(site)
    assert site.call("mail.settings")["relay"] == "available"
    monkeypatch.setenv("OPERONSI_MAIL_PROBES", "new@allow.invalid")
    state = site.call("mail.settings")
    assert state["relay"] == "unverified" and state["checked"] is None and state["relay_ms"] is None
    assert set(state["routes"].values()) == {"unverified"}
    monitor_once(site)
    assert site.call("mail.settings")["routes"]["allow.invalid"] == "accepted"
    monkeypatch.delenv("OPERONSI_SMTP_HOST")
    monitor_once(site)
    state = site.call("mail.settings")
    assert state["relay"] == "unconfigured" and state["checked"] is None and state["relay_ms"] is None
    assert set(state["routes"].values()) == {"unverified"}
    assert not relay.messages


def test_builtin_recipient_domains_are_independent_of_deployment(site, monkeypatch):
    expected = sorted("""qq.com foxmail.com 163.com 126.com yeah.net sina.com 139.com 189.cn gmail.com
                      outlook.com hotmail.com live.com msn.com icloud.com me.com mac.com yahoo.com
                      proton.me protonmail.com""".split())
    monkeypatch.delenv("OPERONSI_SMTP_HOST", raising=False)
    for injected in ("", "qq.com", "else.invalid,*.edu.cn"):
        monkeypatch.setenv("OPERONSI_MAIL_DOMAINS", injected)
        state = site.call("mail.settings")
        assert state["domains"] == expected
        assert state["relay"] == "unconfigured" and state["relay_ms"] is None
        assert state["routes"] == dict.fromkeys(expected, "unverified")
        assert all(mail_notifications._allowed("Name+case@" + domain.upper()) for domain in expected)
        for address in ("private@else.invalid", "name@lab.edu.cn", "name@sub.qq.com", "name@qq.com.example",
                        "me@fakeqq.com", ".name@qq.com", "name.@qq.com", "a..b@qq.com"):
            assert site.request("mail.bind", address=address).status_code == 403
    assert site.call("mail.bind", address="private@qq.com")["delivery"] == "failed"


def test_changed_builtin_domains_invalidate_probe_and_pending_code(site, relay, monkeypatch):
    monitor_once(site)
    assert site.call("mail.settings")["relay"] == "available"
    assert site.call("mail.bind", address="private@allow.invalid")["pending"]
    code = relay.messages[0].get_content().strip().splitlines()[-1]
    monkeypatch.setattr(mail_notifications, "_DOMAINS", frozenset({"other.invalid"}))
    state = site.call("mail.settings")
    assert state["pending"] is None and state["relay_ms"] is None and state["relay"] == "unverified"
    assert site.request("mail.verify", code=code).status_code >= 400
    assert site.call("mail.settings")["address"] is None
    relay.recipients.clear()
    monitor_once(site)
    assert not relay.recipients
    assert site.call("mail.settings")["routes"] == {"other.invalid": "unverified"}
