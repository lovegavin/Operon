"""Real root delivery and review checks under docs/protocol/identity.md."""
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
import hashlib
import json
import smtplib

import pytest

from operonsi import mail_notifications, personal_mail
from test_analysis_queue import build
from test_workspace_contract_review import concurrently, site


def letter(site, to="owner", **extra):
    peer = next(p for p in site.call("mail.contacts")["contacts"] if p["username"] == to)
    return dict(to=to, created_at=peer["created_at"], subject="私密标题", body="正文 <img>\n", **extra)


def test_delivery_snapshot_storage_and_separate_identities(site):
    addr = "~/data/报告.txt"
    assert site.upload("报告.txt", b"original").status_code == 201
    draft = site.cli("mail", "draft", "--args", json.dumps(letter(site, attachments=[addr])))["result"]
    (site.workspace / "data/报告.txt").write_bytes(b"changed")
    usage = site.usage()
    notice = site.mcp("mail__submit", message=draft["message"])
    assert notice["credential"] == "mcp" and notice["sender"] == "alice"
    assert not site.call("mail.list", folder="drafts")["total"]
    assert site.request("mail.submit", message=draft["message"]).status_code >= 400
    assert site.usage()["used_bytes"] > usage["used_bytes"]
    assert site.usage()["uploaded_bytes"] == usage["uploaded_bytes"]
    assert site.call("mail.list", folder="sent")["messages"] == [notice]
    mid = notice["message"]
    assert site.request("mail.read", folder="inbox", message=mid).status_code >= 400
    inbox = site.call("mail.read", auth=site.owner, folder="inbox", message=mid)
    assert inbox["body"].strip() == "正文 <img>" and inbox["subject"] == "私密标题"
    owner = site.accounts.workspace_directory(site.accounts.data_root, "owner")
    original = owner / "mailbox/inbox" / (mid + ".eml")
    parsed = BytesParser(policy=policy.default).parsebytes(original.read_bytes())
    assert next(parsed.iter_attachments()).get_payload(decode=True) == b"original"
    assert site.download("~/mailbox/inbox/" + mid + ".eml", auth=site.owner).status_code >= 400
    args = dict(folder="inbox", message=mid, index=0, sha256=inbox["attachments"][0]["sha256"])
    assert site.request("mail.save", auth=site.owner, path="@root/operator-packages/saved.txt", **args).status_code >= 400
    site.call("mail.save", auth=site.owner, path="~/data/saved.txt", **args)
    assert (owner / "data/saved.txt").read_bytes() == b"original"
    site.call("mail.trash", auth=site.owner, folder="inbox", message=mid)
    assert not original.exists() and site.call("mail.list", auth=site.owner, folder="trash")["total"] == 1
    site.call("mail.delete", auth=site.owner, message=mid)
    assert site.call("mail.list", auth=site.owner, folder="trash")["total"] == 0
    assert site.call("mail.list", folder="sent")["total"] == 1


def test_stale_identity_over_quota_and_plan_rejection(site):
    payload = letter(site, "alice")
    site.limits(storage_bytes=1)
    assert site.request("mail.send", auth=site.owner, **payload).status_code == 413
    assert not site.call("mail.list", auth=site.owner, folder="sent")["total"]
    assert not site.call("mail.list", folder="inbox")["total"]
    site.limits(storage_bytes=0)
    (site.workspace / "data/report.dat").write_text('{"schema":"asset-plan/1"}')
    assert site.request("mail.send", **letter(site, attachments=["~/data/report.dat"])).status_code == 403
    site.accounts.delete("alice")
    site.create("alice")
    assert site.request("mail.send", auth=site.owner, **payload).status_code == 409
    assert not site.call("mail.list", auth=site.owner, folder="sent")["total"]


def test_admin_reviews_verified_capsule_then_wheel_separately(site):
    capsule = build(site.ws)
    address = "~/capsules/entry.opcapsule"
    saved = site.call("workspace.save-capsule", path=address, capsule=capsule)
    msg = letter(site, attachments=[address])
    assert site.request("mail.send", **msg).json()["error"]["code"] == "confirmation_required"
    sent = site.call("mail.send", **msg, confirm_private=True)
    (site.workspace / "capsules/entry.opcapsule").unlink()
    args = dict(message=sent["message"], index=0, sha256=saved["sha256"])
    assert site.request("mail.review", **args, decision="accept").status_code == 403
    assert site.request("mail.review", **dict(args, sha256="0" * 64), decision="accept", auth=site.owner).status_code == 409
    site.call("mail.review", **args, decision="reject", auth=site.owner)
    assert not any((site.shared / "capsules").iterdir())
    reviewed = site.call("mail.review", **args, decision="accept", auth=site.owner)
    assert reviewed["sender"] == "alice" and reviewed["reviewer"] == "owner"
    assert site.call("mail.list", folder="notifications", auth=site.owner)["total"] == 2
    wheel = site.call("library.adopt", auth=site.owner, file=reviewed["path"], sha256=saved["sha256"])
    shared = site.shared / wheel["file"].split("/", 1)[1]
    local = site.workspace / "data" / shared.name
    local.write_bytes(shared.read_bytes())
    shared.unlink()
    msg = site.call("mail.send", **letter(site, attachments=["~/data/" + local.name]))
    submitted = site.call("mail.review", message=msg["message"], index=0, auth=site.owner,
                          sha256=hashlib.sha256(local.read_bytes()).hexdigest(), decision="accept")
    assert shared.read_bytes() == local.read_bytes()
    assert site.call("library.review", auth=site.owner, file=submitted["path"])["origin"] == submitted["path"]
    assert not (site.accounts.data_root / "libraries" / capsule).exists()


def test_verified_addresses_sender_only_and_relay_errors(site, monkeypatch):
    sent = []

    class Relay:
        def send_message(self, msg):
            if len(sent) == 2:
                raise smtplib.SMTPRecipientsRefused({})
            sent.append(msg)

    @contextmanager
    def capture():
        yield Relay()

    monkeypatch.setattr(mail_notifications, "_DOMAINS", frozenset({"example.org"}))
    monkeypatch.setattr(mail_notifications, "_relay", capture)
    assert site.request("mail.bind", address="private@example.net").status_code == 403
    site.call("mail.bind", address="private@example.org")
    assert site.request("mail.verify", code="bad").status_code >= 400
    site.call("mail.verify", code=sent[0].get_content().splitlines()[-1])
    assert site.upload("private.csv", b"sample").status_code == 201
    for expected in ("accepted", "rejected"):
        site.call("mail.send", auth=site.owner, **letter(site, "alice"))
        assert site.call("mail.settings")["delivery"] == expected
    assert site.call("mail.list", folder="inbox")["total"] == 2
    assert sent[1].get_content().strip() == "您收到了一封来自 owner 的站内邮件。"
    assert not list(sent[1].iter_attachments()) and sent[1]["Subject"] == "OperonSI"
    site.call("mail.unbind")
    assert site.call("mail.settings")["address"] is None


def test_mail_capsules_across_accounts_require_original_local_bindings(site):
    from runtime_assets import install

    install(site.accounts.data_root)
    bob = site.create("bob")
    example = site.call("analysis.discover")["example"]

    def select(auth):
        raw = example["inputs"]["csv"].encode()
        assert site.upload("source.csv", raw, auth=auth).status_code == 201
        item = site.call("analysis.inspect", path="~/data/source.csv", graph_inputs=True, auth=auth)
        saved = site.call("analysis.save", graph=json.dumps(example["graph"]), files={"csv": item},
                          create_only=True, auth=auth)
        return {"revision": saved["revision"], "binding_sha256": saved["binding_sha256"], "files": {}}

    def receive(name, capsule):
        path = "~/capsules/" + name + ".opcapsule"
        saved = site.call("workspace.save-capsule", path=path, capsule=capsule)
        sent = site.call("mail.send", **letter(site, "bob", attachments=[path]), confirm_private=True)
        args = dict(folder="inbox", message=sent["message"], auth=bob)
        msg = site.call("mail.read", **args)
        assert msg["attachments"][0]["sha256"] == saved["sha256"]
        site.call("mail.save", **args, index=0, sha256=saved["sha256"], path=path)

        def open_copy(command, **fields):
            reply = site.client.post("/api/execute", headers=bob, json={
                "command": "analysis." + command, "args": fields, "source_path": path})
            assert reply.status_code == 200 and reply.json()["ok"], reply.text
            return reply.json()["result"]

        view = open_copy("inspect-capsule")
        assert view["capsule_id"] == capsule
        assert open_copy("import-capsule", capsule=capsule)["capsule_id"] == capsule
        return view

    sender = select(site.alice)
    local = site.call("analysis.build-files", local_inputs=True, **sender)["capsule_id"]
    portable = site.call("analysis.build-files", **sender)["capsule_id"]
    original = site.call("analysis.run", capsule=local)
    assert original["status"] == "succeeded"
    received = receive("embedded", portable)
    assert not received.get("local_only")
    replay = site.call("analysis.run", auth=bob, capsule=portable)
    assert replay["status"] == "succeeded"
    assert replay["steps"][0]["outputs"] == original["steps"][0]["outputs"]
    assert replay["file_sha256"] == original["file_sha256"] and replay["file_sha256"]
    assert replay["result"] == original["result"]

    # Even the same graph revision and identical bytes at the same virtual path
    # cannot substitute for the original account's private bindings.
    recipient = select(bob)
    assert recipient["revision"] == sender["revision"]
    received = receive("references", local)
    assert received["local_only"] and received["run_supported"] is False
    assert site.call("analysis.preview", auth=bob, capsule=local)["run_supported"] is False
    for command, fields in [("analysis.run", {}), ("analysis.submit", {"request_id": "from-mail"})]:
        reply = site.request(command, auth=bob, capsule=local, **fields).json()
        assert not reply["ok"] and reply["error"]["code"] == "local_only", reply
    own = site.call("analysis.build-files", auth=bob, local_inputs=True, **recipient)["capsule_id"]
    assert own != local
    rebuilt = site.call("analysis.run", auth=bob, capsule=own)
    assert rebuilt["status"] == "succeeded"
    assert rebuilt["file_sha256"] == replay["file_sha256"]


def test_concurrent_opposite_delivery_and_draft_replay(site):
    bob = site.create("bob")
    forward = letter(site, "bob")
    backward = letter(site, "alice")
    draft = site.call("mail.draft", **forward)

    def submit():
        return site.request("mail.submit", message=draft["message"])

    first, second, other = concurrently(submit, submit, lambda: site.request("mail.send", auth=bob, **backward))
    assert other.status_code == 200
    statuses = sorted([first.status_code, second.status_code])
    assert statuses[0] == 200 and 400 <= statuses[1] < 500
    for auth in (site.alice, bob):
        assert site.call("mail.list", auth=auth, folder="sent")["total"] == 1
        assert site.call("mail.list", auth=auth, folder="inbox")["total"] == 1
        assert not site.call("mail.list", auth=auth, folder="drafts")["total"]
    assert site.call("mail.list", folder="trash")["messages"][0]["message"] == draft["message"]


def test_self_delivery_keeps_independent_copies_and_deletion(site):
    payload = letter(site, "alice")
    sent = site.call("mail.send", **payload)
    received, = site.call("mail.list", folder="inbox")["messages"]
    assert received["message"] != sent["message"]
    before = site.usage()["used_bytes"]
    for folder, entry in (("inbox", received), ("sent", sent)):
        message = entry["message"]
        assert site.call("mail.read", folder=folder, message=message)["body"].strip() == payload["body"].strip()
        site.call("mail.trash", folder=folder, message=message)
        site.call("mail.delete", message=message)
        after = site.usage()["used_bytes"]
        assert after < before
        before = after
    assert after == 0


@pytest.mark.parametrize("failure", ["disk", "revoked"])
def test_delivery_failure_rolls_back_both_copies_and_preserves_draft(site, monkeypatch, failure):
    before = site.call("mail.draft", **letter(site))
    initial = site.usage()["used_bytes"], site.usage(site.owner)["used_bytes"]
    credential = site.accounts.issue_api_key("alice", scope="@all")
    publish = personal_mail.publish
    attempts = []

    def inject(*args, **kwargs):
        attempts.append(args[1].parent.name)
        if len(attempts) == 2:
            if failure == "disk":
                raise OSError("test write failure")
            site.accounts.revoke_mcp_key(credential["key_id"], username="alice", kind="api")
        return publish(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(personal_mail, "publish", inject)
        response = site.request("mail.submit", auth=site.headers(credential["key"]), message=before["message"])
    assert attempts == ["sent", "inbox"]
    if failure == "revoked":
        assert response.status_code == 401
    else:
        assert response.status_code >= 400
    assert site.call("mail.list", folder="drafts")["messages"] == [before]
    assert not site.call("mail.list", folder="sent")["total"]
    assert not site.call("mail.list", auth=site.owner, folder="inbox")["total"]
    assert initial == (site.usage()["used_bytes"], site.usage(site.owner)["used_bytes"])
    site.call("mail.submit", message=before["message"])
    assert site.call("mail.list", auth=site.owner, folder="inbox")["total"] == 1
