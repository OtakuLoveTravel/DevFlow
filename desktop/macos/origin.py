"""Validate the fixed desktop origin and generate the matching Info.plist."""

import ipaddress
import plistlib
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ORIGIN = re.compile(r"https?://[a-z0-9.-]+(?::[0-9]{1,5})?/?", re.IGNORECASE | re.ASCII)
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
INVALID = "请使用 HTTP 或 HTTPS 服务根地址，例如 http://192.168.1.105:8000，不附登录信息、路径或查询参数。"


def normalized_origin(value: str) -> str:
    value = value.strip()
    if len(value) > 512 or not ORIGIN.fullmatch(value):
        raise ValueError(INVALID)
    url = urlsplit(value)
    host = url.hostname or ""
    try:
        port = url.port
    except ValueError:
        raise ValueError(INVALID) from None
    if port == 0 or len(host) > 253 or any(not LABEL.fullmatch(part) for part in host.split(".")):
        raise ValueError(INVALID)
    # Reject non-canonical numeric forms that WebKit could interpret as an IPv4 address.
    if all(re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)", part) for part in host.split(".")):
        try:
            if str(ipaddress.IPv4Address(host)) != host:
                raise ValueError(INVALID)
        except ValueError:
            raise ValueError(INVALID) from None
    if port == {"http": 80, "https": 443}[url.scheme]:
        port = None
    return f"{url.scheme}://{host}" + (f":{port}" if port is not None else "")


def settings(value: str) -> dict:
    origin = normalized_origin(value)
    # Only explicitly HTTP builds relax ATS for WKWebView, not native networking.
    # Web navigation remains pinned to the chosen origin in Destination.matches.
    transport = {"NSAllowsLocalNetworking": True}
    if origin.startswith("http://"):
        transport["NSAllowsArbitraryLoadsInWebContent"] = True
    return dict(
        CFBundleDisplayName="DevFlow", CFBundleName="DevFlow",
        CFBundleIdentifier="org.devflow.workspace.mac", CFBundleVersion="8",
        CFBundleShortVersionString="1.1.5", CFBundleLocalizations=["zh-Hans", "en"],
        CFBundleExecutable="DevFlow", CFBundlePackageType="APPL", CFBundleIconFile="DevFlow.icns",
        LSMinimumSystemVersion="13.0", NSPrincipalClass="NSApplication",
        NSHighResolutionCapable=True, DevFlowOrigin=origin, NSAppTransportSecurity=transport,
        CFBundleURLTypes=[dict(CFBundleURLName="org.devflow.workspace.mac", CFBundleURLSchemes=["devflow"])],
    )


if __name__ == "__main__":
    try:
        Path(sys.argv[2]).write_bytes(plistlib.dumps(settings(sys.argv[1])))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
