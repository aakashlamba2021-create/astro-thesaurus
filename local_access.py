"""
Refuses requests addressed to a host name that is not this server's.

A web page can point its own domain at 127.0.0.1 (DNS rebinding). The browser
then treats this server as part of that page, so neither CORS nor the Origin
check applies. The Host header still carries the foreign name.
"""
import ipaddress

from starlette.responses import PlainTextResponse

import config

LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}


def host_name(header):
    """'LOCALHOST:8000' -> 'localhost', '[::1]:8000' -> '::1'."""
    header = header.strip().lower()
    if header.startswith("["):
        return header[1:].partition("]")[0]
    return header.rpartition(":")[0] if header.count(":") == 1 else header


def _is_ip(name):
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def host_allowed(header):
    """
    This computer's own names are always allowed, and those in
    ASTRO_ALLOWED_HOSTS. A server opened to the network with ASTRO_HOST also
    answers to that name and to any IP address, which cannot be rebound.
    """
    name = host_name(header).rstrip(".")
    if name in LOCAL_NAMES or name in config.ALLOWED_HOSTS or "*" in config.ALLOWED_HOSTS:
        return True
    return config.HOST not in LOCAL_NAMES and (name == config.HOST.lower() or _is_ip(name))


class LocalHostOnly:
    """ASGI middleware for HTTP and WebSocket requests."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            hosts = [v.decode("latin-1") for k, v in scope["headers"] if k == b"host"]
            if not all(host_allowed(h) for h in hosts):
                if scope["type"] == "websocket":
                    await receive()
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await PlainTextResponse(
                        "This host name is not allowed. Add it to ASTRO_ALLOWED_HOSTS to use it.",
                        status_code=400)(scope, receive, send)
                return
        await self.app(scope, receive, send)
