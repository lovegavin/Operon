"""Personal keys and administrator operations under docs/protocol/identity.md."""

import re

from .accounts import _ACCOUNT_APPROVALS
from .mcp_service import client_config

COMMANDS = {
    **{command: (command.replace(".", " ").replace("-", " ").capitalize(), "invoke", "admin")
       for command in _ACCOUNT_APPROVALS},
    **{f"{kind}-token.{verb}": (f"{verb.title()} personal {kind.upper()} credentials",
                               "query" if verb == "list" else "invoke", "user")
       for kind in ("mcp", "api") for verb in ("issue", "list", "revoke")},
}


def _schema(required=(), **fields):
    return {"type": "object", "additionalProperties": False,
            "properties": {name: {"type": kind} for name, kind in fields.items()},
            "required": list(required)}


SCHEMAS = {name: _schema(("name", "created_at"), name="string", created_at="string")
           for name in _ACCOUNT_APPROVALS}
SCHEMAS["account.set-role"] = _schema(("name", "created_at", "role"), name="string", created_at="string", role="string")
SCHEMAS["account.create"] = _schema(("name",), name="string")
for _kind in ("mcp", "api"):
    SCHEMAS[f"{_kind}-token.issue"] = _schema(account="string", name="string", scope="string", expires="string")
    SCHEMAS[f"{_kind}-token.list"] = _schema(all="boolean")
    SCHEMAS[f"{_kind}-token.revoke"] = _schema(("key_id",), key_id="string")


def execute(root, accounts, account, command, args, *, authorize):
    from src.web.v0.errors import ApiError

    schema = SCHEMAS[command]
    if (args.keys() - schema["properties"].keys() or set(schema["required"]) - args.keys()
            or any(not isinstance(val, bool if schema["properties"][key]["type"] == "boolean" else str)
                   for key, val in args.items())):
        raise ApiError("invalid_argument", "Invalid command fields")
    actor = authorize()
    username = actor["username"]
    family, action = command.split(".")
    if family == "account":
        name = args["name"]
        if action == "create":
            return accounts.create(name, actor=actor)
        created = args["created_at"]
        if action == "set-role":
            return {"account": accounts.set_role(actor, name, args["role"], created_at=created)}
        if action == "transfer-owner":
            return {"account": accounts.transfer_owner(actor, name, created_at=created)}
        result = getattr(accounts, action)(name, actor=actor, created_at=created)
        if action == "reset":
            return {"account": {"username": name}, "password": result}
        return {"account": result or {"username": name}, "action": action}

    kind = family.removesuffix("-token")
    if action == "list":
        keys = accounts.list_mcp_keys(username, include_revoked=args.get("all", False), kind=kind)
        authorize()
        return {"keys": keys}
    if action == "revoke":
        accounts.revoke_mcp_key(args["key_id"], username=username, kind=kind, created_at=actor["created_at"])
        return {"key_id": args["key_id"], "revoked": True}
    if args.get("account", username) != username:
        raise ApiError("permission_denied", "Credentials belong to the signed-in account")
    match = re.fullmatch(r"([1-9][0-9]{0,4})([dhm])", args.get("expires", "7d"))
    if not match:
        raise ApiError("invalid_argument", "Choose a finite lifetime in minutes, hours or days")
    ttl = int(match[1]) / {"d": 1, "h": 24, "m": 1440}[match[2]]
    generation = accounts.peer_generation(username)
    authorize()
    issued = accounts.issue_mcp_key(username, ttl, args.get("scope", "@results"),
                                    name=args.get("name", "").strip() or kind.upper(), kind=kind,
                                    created_at=actor["created_at"], generation=generation)
    if kind == "mcp":
        issued["mcp_config"] = client_config(issued["key"], endpoint=getattr(accounts, "mcp_endpoint", None), root=root)
    return {"account": username, "action": kind + "_key_issued", **issued}
