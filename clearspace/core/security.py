"""Windows security status, read-only.

- Defender: `Get-MpComputerStatus` through PowerShell. No scan is started and no setting is
  changed. If the command is unavailable, the caller is told so instead of guessing.
- Authenticode: `Get-AuthenticodeSignature` for one file at a time, cached, used to show
  signature state in the startup / process tables.

Other platforms return `available: False` with a reason. No data leaves the machine.
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


@dataclass(frozen=True)
class DefenderStatus:
    available: bool
    antivirus_enabled: bool | None = None
    realtime_enabled: bool | None = None
    signature_age_days: int | None = None
    signature_updated: str = ""
    quick_scan_end: str = ""
    error: str = ""


@dataclass(frozen=True)
class SignatureStatus:
    available: bool
    status: str = ""
    signer: str = ""
    error: str = ""


def _powershell(script: str, timeout: float = 8.0) -> tuple[str, str]:
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=timeout,
            creationflags=_CREATE_NO_WINDOW)
        return result.stdout.strip(), result.stderr.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return "", str(exc)


def defender_status() -> DefenderStatus:
    if sys.platform != "win32":
        return DefenderStatus(False, error="Windows Defender is only available on Windows.")
    script = (
        "Get-MpComputerStatus | Select-Object AntivirusEnabled,RealTimeProtectionEnabled,"
        "AntivirusSignatureAge,AntivirusSignatureLastUpdated,QuickScanEndTime "
        "| ConvertTo-Json -Compress")
    out, err = _powershell(script)
    if not out:
        return DefenderStatus(False, error=err or "Get-MpComputerStatus returned no data.")
    try:
        data = json.loads(out)
    except ValueError:
        return DefenderStatus(False, error="Could not parse Defender status output.")
    return DefenderStatus(
        available=True,
        antivirus_enabled=bool(data.get("AntivirusEnabled")),
        realtime_enabled=bool(data.get("RealTimeProtectionEnabled")),
        signature_age_days=int(data["AntivirusSignatureAge"])
        if data.get("AntivirusSignatureAge") is not None else None,
        signature_updated=str(data.get("AntivirusSignatureLastUpdated") or ""),
        quick_scan_end=str(data.get("QuickScanEndTime") or ""))


_signature_cache: dict[str, SignatureStatus] = {}


def signature_status(path: str, use_cache: bool = True) -> SignatureStatus:
    if sys.platform != "win32":
        return SignatureStatus(False, error="Digital signatures are checked on Windows only.")
    if not path:
        return SignatureStatus(False, error="No executable path.")
    if use_cache and path in _signature_cache:
        return _signature_cache[path]
    safe = path.replace("'", "''")
    script = (
        f"$s = Get-AuthenticodeSignature -LiteralPath '{safe}'; "
        "if ($s) { [pscustomobject]@{Status=[string]$s.Status; "
        "Signer=if ($s.SignerCertificate) { [string]$s.SignerCertificate.Subject } else { '' }} "
        "| ConvertTo-Json -Compress }")
    out, err = _powershell(script, timeout=6.0)
    if not out:
        result = SignatureStatus(False, error=err or "No signature data.")
    else:
        try:
            data = json.loads(out)
            result = SignatureStatus(True, str(data.get("Status") or ""),
                                     str(data.get("Signer") or ""))
        except ValueError:
            result = SignatureStatus(False, error="Could not parse signature output.")
    _signature_cache[path] = result
    return result


def has_unsigned_indicator(status: SignatureStatus) -> bool:
    return status.available and status.status.lower() in {"notsigned", "hashmismatch",
                                                          "notsupported", "invalidsignature"}
