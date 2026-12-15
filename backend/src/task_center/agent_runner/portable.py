"""Stdlib-only client primitives, also embedded in the single-file bootstrap."""
import errno
import os
from pathlib import Path
import subprocess

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def lock_runner(stream):
    """Lock byte zero until close, including on an initially empty file."""
    if os.name == 'nt':
        import msvcrt
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise BlockingIOError from None
            raise
    else:
        import fcntl
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def private_key_file(path):
    if not path.is_file():
        return False
    if os.name != 'nt':
        return not (path.stat().st_mode & 0o077)
    # Windows stat() synthesizes Unix group/other bits. Inspect the real DACL.
    # Pass the literal path as data, never interpolate it into PowerShell code.
    check = r"""
$ErrorActionPreference = 'Stop'
$acl = Get-Acl -LiteralPath $env:DEVFLOW_ACL_FILE
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$trusted = @($me, 'S-1-5-18', 'S-1-5-32-544')
if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin $trusted) { exit 1 }
$rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
if (!$rules.Count) { exit 1 }
foreach ($rule in $rules) {
    if ($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Value -notin $trusted) { exit 1 }
}
exit 0
"""
    shell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    return subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Command', check],
                          creationflags=NO_WINDOW, env={**os.environ, 'DEVFLOW_ACL_FILE':str(path)},
                          capture_output=True, timeout=15).returncode == 0
