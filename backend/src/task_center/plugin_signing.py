"""Ed25519 release identity. No network calls or use of member credentials."""
import base64
import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def _key():
    from task_center.core.database import DATA_DIR
    path = Path(os.environ.get('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE', DATA_DIR/'.signing/plugins.ed25519'))
    if not path.is_absolute() or path.parent.is_symlink():
        raise ValueError('PLUGIN_KEY_PATH_INVALID')
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.exists():
        # Publish only complete files. Concurrent first downloads must use the winner's key.
        fd, tmp = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as output:
                output.write(Ed25519PrivateKey.generate().private_bytes_raw())
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            os.unlink(tmp)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or (os.name != 'nt' and info.st_mode & 0o077):
        raise ValueError('PLUGIN_KEY_PERMISSIONS')
    with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)), 'rb') as source:
        return Ed25519PrivateKey.from_private_bytes(source.read(33))


def encode(data):
    return base64.b64encode(data).decode('ascii')


def signature(payload):
    key = _key()
    public = key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    message = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    return dict(algorithm='Ed25519', public_key=encode(public),
                fingerprint=hashlib.sha256(public).hexdigest(),
                payload=encode(message), signature=encode(key.sign(message)))


def sign_manifest(manifest):
    return {**manifest, 'signature':signature(manifest)}
