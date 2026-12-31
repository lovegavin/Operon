"""Local interface selection for docs/protocol/remote-connection.md."""

from __future__ import annotations

import contextlib
import ipaddress
import os
import socket

import psutil

_LAN = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))


def _primary(family):
    # Select the OS's outgoing interface. A UDP connect here sends no payload.
    with socket.socket(family, socket.SOCK_DGRAM) as route:
        route.connect(("192.0.2.1" if family == socket.AF_INET else "2001:db8::1", 9))
        return route.getsockname()[0]


def lan_addresses():
    """Return unique, active LAN addresses, preferring the default route."""
    stats = psutil.net_if_stats()
    candidates = {}
    for name, rows in psutil.net_if_addrs().items():
        status = stats.get(name)
        if not status or not status.isup or "loopback" in str(getattr(status, "flags", "")).lower():
            continue
        if name.lower() == "lo" or name.lower().startswith("loopback"):
            continue
        for row in rows:
            if row.family not in (socket.AF_INET, socket.AF_INET6) or "%" in row.address:
                continue
            ip = ipaddress.ip_address(row.address)
            if any(ip in network for network in _LAN):
                candidates[str(ip)] = row.family
    preferred = []
    for family in (socket.AF_INET, socket.AF_INET6):
        if family in candidates.values():
            with contextlib.suppress(OSError):
                selected = _primary(family)
                if selected in candidates:
                    preferred.append(selected)
    return preferred + sorted(set(candidates).difference(preferred), key=lambda ip: (":" in ip, ip))


@contextlib.contextmanager
def bind_addresses(hosts, port):
    """Pre-bind every interface on the same port before reporting readiness."""
    with contextlib.ExitStack() as stack:
        sockets = []
        for host in hosts:
            family = socket.AF_INET6 if ":" in host else socket.AF_INET
            sock = stack.enter_context(socket.socket(family, socket.SOCK_STREAM))
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.bind((host, port))
            sockets.append(sock)
        yield sockets
