"""
End to end: a job context on a real Camoufox behind PublicGateway reaches no private address.

Needs a Camoufox browser (`python -m camoucat fetch`); run with
`python -m pytest -m integration`.
"""

import asyncio
import socket

import pytest
from camoucat.async_api import AsyncCamoufox, AsyncNewContext
from playwright.async_api import Error

from camoufox_rest import _rest_proxy as gateway_module
from camoufox_rest.rest import PUBLIC_ONLY_PREFS

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_rest_gateway_blocks_browser_private_egress(monkeypatch):
    private_connections = []
    requested_hosts = []

    async def private_listener(reader, writer):
        private_connections.append(True)
        writer.close()
        await writer.wait_closed()

    private_server = await asyncio.start_server(private_listener, "127.0.0.1", 0)
    private_port = private_server.sockets[0].getsockname()[1]
    private_url = f"http://127.0.0.1:{private_port}/private"

    async def origin(reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            path = request.split(b" ", 2)[1]
            if path == b"/redirect":
                response = (
                    f"HTTP/1.1 302 Found\r\nLocation: {private_url}\r\n"
                    "Content-Length: 0\r\nConnection: close\r\n\r\n"
                ).encode()
            else:
                if path == b"/subresource":
                    body = f'<img src="{private_url}">'.encode()
                elif path == b"/websocket":
                    body = (
                        f"<body><script>const ws = new WebSocket("
                        f"'ws://127.0.0.1:{private_port}/socket');"
                        "ws.onerror = () => document.body.dataset.ws = 'error';"
                        "ws.onopen = () => document.body.dataset.ws = 'open';</script>"
                    ).encode()
                else:
                    body = b"<title>Public control</title>"
                response = (
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                    + body
                )
            writer.write(response)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    origin_server = await asyncio.start_server(origin, "127.0.0.1", 0)
    origin_port = origin_server.sockets[0].getsockname()[1]
    loop = asyncio.get_running_loop()
    real_connect = loop.sock_connect
    real_resolve = gateway_module.resolve_public

    async def resolve(host, port):
        requested_hosts.append(host)
        if host == "gateway.test":
            return [
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.215.14", port))
            ]
        return await real_resolve(host, port)

    async def connect(sock, address):
        if address == ("93.184.215.14", origin_port):
            return await real_connect(sock, ("127.0.0.1", origin_port))
        return await real_connect(sock, address)

    monkeypatch.setattr(gateway_module, "resolve_public", resolve)
    monkeypatch.setattr(loop, "sock_connect", connect)

    try:
        async with gateway_module.PublicGateway(timeout=3) as gateway:
            async with AsyncCamoufox(
                headless=True,
                geoip=False,
                proxy={"server": f"socks5://127.0.0.1:{gateway.port}"},
                firefox_user_prefs=dict(PUBLIC_ONLY_PREFS),
            ) as browser:
                # A job's context, as the service makes it: no proxy of its own.
                context = await AsyncNewContext(browser)
                page = await context.new_page()
                base_url = f"http://gateway.test:{origin_port}"
                await page.goto(base_url)
                assert await page.title() == "Public control"

                for path in ("/redirect", "/subresource", "/websocket"):
                    before = len(requested_hosts)
                    try:
                        await page.goto(base_url + path)
                    except Error:
                        pass
                    if path == "/subresource":
                        await page.wait_for_function(
                            "document.querySelector('img').complete"
                        )
                    elif path == "/websocket":
                        # Through the DOM: page globals are invisible to evaluate().
                        await page.wait_for_function(
                            "document.body.dataset.ws !== undefined", timeout=5000
                        )
                        assert await page.evaluate("document.body.dataset.ws") == "error"
                    assert "127.0.0.1" in requested_hosts[before:]
                    await asyncio.sleep(0.1)
                    assert not private_connections
    finally:
        origin_server.close()
        private_server.close()
        await origin_server.wait_closed()
        await private_server.wait_closed()
