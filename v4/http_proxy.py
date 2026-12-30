"""Per-workspace HTTPS tunnel. Only public IPs on 443, resolved and pinned before connecting."""

import ipaddress
import re
import select
import socket
import time


def public_endpoints(host):
    entries = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not entries:
        raise PermissionError()
    for _, _, _, _, addr in entries:
        ip = ipaddress.ip_address(addr[0])
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_loopback
            or ip.is_unspecified
            or ip.is_link_local
            or ip.is_private
            or (
                ip.version == 6
                and (
                    ip.ipv4_mapped
                    or ip.sixtofour
                    or ip.teredo
                    or ip in ipaddress.ip_network("64:ff9b::/96")
                )
            )
        ):
            raise PermissionError()
    return sorted(entries, key=lambda x: x[0] != socket.AF_INET)


def handle_proxy(sock, log):
    start = time.monotonic()
    host = ""
    status = 403
    count = 0
    upstream = None
    try:
        sock.settimeout(15)
        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            block = sock.recv(2048)
            if not block or len(buf) > 16000:
                return
            buf += block
        match = re.fullmatch(
            rb"CONNECT ([A-Za-z0-9.-]{1,253}):443 HTTP/1\.[01]",
            buf.partition(b"\r\n")[0],
        )
        if not match:
            return
        host = match[1].decode("ascii").lower().rstrip(".")
        if "." not in host or host.endswith(
            (".local", ".internal", ".localdomain", ".localhost", ".home.arpa", ".lan")
        ):
            return
        addresses = public_endpoints(host)
        status = 502
        for family, kind, proto, _, addr in addresses:
            peer = socket.socket(family, kind, proto)
            peer.settimeout(12)
            try:
                peer.connect(addr)
                upstream = peer
                break
            except OSError:
                peer.close()
        if upstream is None:
            return
        sock.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        status = 200
        while time.monotonic() - start < 300:
            ready, _, _ = select.select([sock, upstream], [], [], 60)
            if not ready:
                break
            for x in ready:
                block = x.recv(65536)
                if not block:
                    return
                if x is upstream:
                    count += len(block)
                    sock.sendall(block)
                else:
                    upstream.sendall(block)
    except (OSError, ValueError):
        pass
    finally:
        if upstream:
            upstream.close()
        if status != 200:
            try:
                sock.sendall(
                    (
                        "HTTP/1.1 %d Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
                        % status
                    ).encode()
                )
            except OSError:
                pass
        log(
            dict(
                host=host,
                status=status,
                port=443,
                bytes=count,
                elapsed_ms=int(1000 * (time.monotonic() - start)),
            )
        )
