"""Command-line entry point for the OurGroceries MCP server."""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Sequence

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_MIN_SECRET_LENGTH = 32
_SECRET_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the OurGroceries MCP server.")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport to run (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="HTTP host for streamable-http (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8000")),
        help="HTTP port for streamable-http (default: $PORT or 8000).",
    )
    return parser.parse_args(argv)


def configure_http(mcp, host: str) -> None:
    """Prepare the Streamable HTTP transport, guarding a public bind.

    Remote MCP clients such as Claude custom connectors can't send a static
    auth header, so on a public host the endpoint is served only at
    ``/<MCP_PATH_SECRET>/mcp`` and every other path answers 404. The secret
    must be long and random; treat the full URL like a password.
    """
    from mcp.server.transport_security import TransportSecuritySettings

    secret = os.environ.get("MCP_PATH_SECRET", "").strip()
    public = host not in _LOOPBACK_HOSTS
    if public and (len(secret) < _MIN_SECRET_LENGTH or not _SECRET_PATTERN.match(secret)):
        sys.exit(
            "Refusing to serve on a public host: set MCP_PATH_SECRET to a random value "
            f"of at least {_MIN_SECRET_LENGTH} letters, digits, '-' or '_'."
        )
    if secret:
        mcp.settings.streamable_http_path = f"/{secret}/mcp"

    # Stateless mode keeps working across restarts (Render free instances sleep).
    mcp.settings.stateless_http = True

    if public:
        hosts = [
            h.strip()
            for h in (
                os.environ.get("RENDER_EXTERNAL_HOSTNAME", ""),
                *os.environ.get("PUBLIC_HOSTNAMES", "").split(","),
            )
            if h.strip()
        ]
        mcp.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=bool(hosts),
            allowed_hosts=hosts,
            allowed_origins=[f"https://{h}" for h in hosts],
        )


def main(argv: Sequence[str] | None = None) -> None:
    """Run the MCP server with the selected transport."""
    args = _parse_args(argv)

    # Importing the server after parsing lets ``--help`` work without credentials.
    from .server import mcp

    mcp.settings.host = args.host
    mcp.settings.port = args.port
    if args.transport == "streamable-http":
        configure_http(mcp, args.host)
        import uvicorn

        # No access log: request paths carry the URL secret.
        uvicorn.run(
            mcp.streamable_http_app(),
            host=args.host,
            port=args.port,
            log_level=mcp.settings.log_level.lower(),
            access_log=False,
        )
        return
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
