#!/usr/bin/env python3
"""Canonical entrypoint shim delegating to mcp_servers.mathesis_mcp_server."""
import sys
from mcp_servers import mathesis_mcp_server as _impl

if __name__ == "__main__":
    _impl.main()
else:
    sys.modules[__name__] = _impl
