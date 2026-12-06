"""
Ping output parser.

Behavioural copy of `parse_ping_output()` from Francesco's prototype
(`00_infos/ping-dashboard.zip` → `main.py`). Sprint 1 captures this
exact behaviour with golden tests; Sprint 2 may refactor.

Known limitations (documented in tests):
- macOS `-W <ms>` reply outside wait window → reports "No response".
- Italian locale on Linux/macOS (`tempo=`) → not recognised; only
  Windows-branch handles Italian today.
"""

from __future__ import annotations

import math
import re

_WINDOWS_RTT_RE = re.compile(r"(?:[Tt]empo|[Zz]eit)[<=](\d+)ms|[Tt]ime[<=](\d+)ms", re.ASCII)
_UNIX_RTT_RE = re.compile(r"(?:time|tempo)[<=](\d+(?:\.\d+)?)\s*ms", re.ASCII)


def parse_ping_output(output: str, os_name: str) -> dict:
    """Parse ping output for latency and packet loss.

    Args:
        output: Combined stdout+stderr of the `ping` invocation.
        os_name: Result of `platform.system()` — "Windows" branches into
            Italian/English regex; anything else uses the Unix branch.

    Returns:
        dict with keys: rtt_ms (float|None), success (bool), error (str|None).
    """
    result: dict = {"rtt_ms": None, "success": False, "error": None}

    if not isinstance(output, str):
        result["error"] = "No response"
        return result

    if os_name == "Windows":
        # Match "Tempo=XXms" or "time=XXms"
        match = _WINDOWS_RTT_RE.search(output)
        rtt_ms = float(match.group(1) or match.group(2)) if match else None
        if rtt_ms is not None and math.isfinite(rtt_ms):
            result["rtt_ms"] = rtt_ms
            result["success"] = True
        elif "host non raggiungibile" in output.lower() or "unreachable" in output.lower():
            result["error"] = "Host unreachable"
        elif (
            "timeout" in output.lower()
            or "timed out" in output.lower()
            or re.search(r"\bscadut[oa]\b", output.lower())
        ):
            result["error"] = "Request timed out"
        else:
            result["error"] = "No response"
    else:
        # macOS / Linux: "time=12.3 ms"
        match = _UNIX_RTT_RE.search(output)
        rtt_ms = float(match.group(1)) if match else None
        if rtt_ms is not None and math.isfinite(rtt_ms):
            result["rtt_ms"] = rtt_ms
            result["success"] = True
        elif re.search(
            r"\b\d+ packets transmitted,\s*[1-9]\d* (?:packets )?received,\s*0(?:\.0+)?% packet loss\b",
            output,
        ):
            result["success"] = True
        elif "unreachable" in output.lower():
            result["error"] = "Host unreachable"
        elif "timeout" in output.lower() or "no answer" in output.lower():
            result["error"] = "Request timed out"
        else:
            result["error"] = "No response"

    return result
