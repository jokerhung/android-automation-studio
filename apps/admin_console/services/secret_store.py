from __future__ import annotations

from abc import ABC, abstractmethod
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import csv
import subprocess
import tempfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class SecretStoreError(RuntimeError):
    """A secret could not be securely stored or retrieved."""


class SecretStoreUnsupported(SecretStoreError):
    """No supported OS-backed secret storage is available."""


class SecretStore(ABC):
    @abstractmethod
    def get(self, key: str) -> str | None: ...

    @abstractmethod
    def set(self, key: str, value: str) -> None: ...

    @abstractmethod
    def delete(self, key: str) -> bool: ...

    def protect(self, value: str) -> bytes:
        raise SecretStoreUnsupported("Secret encryption is unavailable.")

    def unprotect(self, value: bytes) -> str:
        raise SecretStoreUnsupported("Secret decryption is unavailable.")


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _blob(data: bytes) -> tuple[_DataBlob, object]:
    buffer = ctypes.create_string_buffer(data)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer


class WindowsDPAPISecretStore(SecretStore):
    """Current-user Windows DPAPI store backed only by encrypted bytes on disk."""

    _DESCRIPTION = "Artemis SMTP credential"
    _ENTROPY = b"Artemis.AdminConsole.SMTP.v1"

    def __init__(self, directory: Path | None = None) -> None:
        if sys.platform != "win32":
            raise SecretStoreUnsupported("SMTP password storage requires Windows DPAPI.")
        base = directory or Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        self._directory = base / "Artemis" / "secrets"

    def _path(self, key: str) -> Path:
        if not key or any(
            c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-"
            for c in key
        ):
            raise SecretStoreError("Invalid secret key.")
        return self._directory / f"{key}.dpapi"

    @staticmethod
    def _crypt32():
        try:
            return ctypes.windll.crypt32, ctypes.windll.kernel32
        except AttributeError as exc:
            raise SecretStoreUnsupported("Windows DPAPI is unavailable.") from exc

    def protect(self, value: str) -> bytes:
        if not value:
            raise SecretStoreError("Refusing to store an empty secret.")
        crypt32, kernel32 = self._crypt32()
        plain, plain_buffer = _blob(value.encode("utf-8"))
        entropy, entropy_buffer = _blob(self._ENTROPY)
        output = _DataBlob()
        if not crypt32.CryptProtectData(
            ctypes.byref(plain),
            self._DESCRIPTION,
            ctypes.byref(entropy),
            None,
            None,
            0,
            ctypes.byref(output),
        ):
            raise SecretStoreError("Windows DPAPI could not protect the SMTP password.")
        try:
            encrypted = ctypes.string_at(output.pbData, output.cbData)
        finally:
            kernel32.LocalFree(output.pbData)
            del plain_buffer, entropy_buffer
        return encrypted

    def set(self, key: str, value: str) -> None:
        encrypted = self.protect(value)
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        try:
            temporary.write_bytes(encrypted)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def get(self, key: str) -> str | None:
        path = self._path(key)
        if not path.exists():
            return None
        return self.unprotect(path.read_bytes())

    def unprotect(self, encrypted: bytes) -> str:
        crypt32, kernel32 = self._crypt32()
        protected, protected_buffer = _blob(encrypted)
        entropy, entropy_buffer = _blob(self._ENTROPY)
        output = _DataBlob()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(protected),
            None,
            ctypes.byref(entropy),
            None,
            None,
            0,
            ctypes.byref(output),
        ):
            raise SecretStoreError("Windows DPAPI could not decrypt the SMTP password.")
        try:
            return ctypes.string_at(output.pbData, output.cbData).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SecretStoreError("The stored SMTP password is invalid.") from exc
        finally:
            kernel32.LocalFree(output.pbData)
            del protected_buffer, entropy_buffer

    def delete(self, key: str) -> bool:
        path = self._path(key)
        if not path.exists():
            return False
        path.unlink()
        return True


class AESGCMSecretStore(SecretStore):
    """Versioned AES-256-GCM ciphertext with a separate per-user key file."""

    PREFIX = b"ARTEMIS-AESGCM-v1\x00"
    AAD = b"Artemis.AdminConsole.SMTP.v1"

    def __init__(self, directory: Path | None = None):
        if directory is None:
            if sys.platform == "win32":
                base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
            elif sys.platform == "darwin":
                base = Path.home() / "Library" / "Application Support"
            else:
                base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
            directory = base / "Artemis" / "secrets"
        self.directory = Path(directory)
        self.key_path = self.directory / "smtp-aes-gcm.key"

    def _secure_directory(self):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if sys.platform == "win32":
            flags = {"creationflags": subprocess.CREATE_NO_WINDOW}
            identity = subprocess.run(
                ["whoami", "/user", "/fo", "csv", "/nh"],
                check=True, capture_output=True, text=True, **flags,
            )
            sid = next(csv.reader(identity.stdout.strip().splitlines()))[-1]
            if not sid.startswith("S-1-"):
                raise SecretStoreError("Unable to determine secret-key file owner.")
            subprocess.run(
                ["icacls", str(self.directory), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"],
                check=True, capture_output=True, **flags,
            )
        else:
            self.directory.chmod(0o700)

    def _key(self, *, create=False):
        try:
            if create and not self.key_path.exists():
                self._secure_directory()
                # Publish a complete key atomically; concurrent writers must use the winner.
                fd, temporary = tempfile.mkstemp(dir=self.directory, prefix=".smtp-key-")
                try:
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(AESGCM.generate_key(bit_length=256))
                        stream.flush()
                        os.fsync(stream.fileno())
                    try:
                        os.link(temporary, self.key_path)
                    except FileExistsError:
                        pass
                finally:
                    Path(temporary).unlink(missing_ok=True)
            key = self.key_path.read_bytes()
            if len(key) != 32:
                raise SecretStoreError("The SMTP encryption key is invalid; restore its backup.")
            return key
        except (OSError, subprocess.SubprocessError) as exc:
            raise SecretStoreError("Unable to access the SMTP encryption key. Restore the key or re-enter the SMTP password.") from exc

    def protect(self, value: str) -> bytes:
        if not value:
            raise SecretStoreError("Refusing to store an empty secret.")
        nonce = os.urandom(12)
        return self.PREFIX + nonce + AESGCM(self._key(create=True)).encrypt(nonce, value.encode("utf-8"), self.AAD)

    def unprotect(self, value: bytes) -> str:
        if not value.startswith(self.PREFIX):
            # Read old DPAPI ciphertext only for migration; new writes always use AES-GCM.
            if sys.platform == "win32":
                return WindowsDPAPISecretStore().unprotect(value)
            raise SecretStoreError("The old SMTP password must be re-entered on this computer.")
        body = value[len(self.PREFIX):]
        try:
            return AESGCM(self._key()).decrypt(body[:12], body[12:], self.AAD).decode("utf-8")
        except (InvalidTag, ValueError, UnicodeDecodeError) as exc:
            raise SecretStoreError("Unable to decrypt the SMTP password. Restore the key or re-enter the password.") from exc

    def _path(self, key):
        if key != "smtp-password":
            raise SecretStoreError("Invalid secret key.")
        return self.directory / "smtp-password.aesgcm"

    def get(self, key):
        path = self._path(key)
        if path.exists():
            return self.unprotect(path.read_bytes())
        legacy = self.directory / "smtp-password.dpapi"
        return self.unprotect(legacy.read_bytes()) if legacy.exists() else None

    def set(self, key, value):
        encrypted = self.protect(value)
        fd, temporary = tempfile.mkstemp(dir=self.directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encrypted)
            os.replace(temporary, self._path(key))
        finally:
            Path(temporary).unlink(missing_ok=True)

    def delete(self, key):
        path = self._path(key)
        existed = path.exists()
        path.unlink(missing_ok=True)
        return existed


def create_secret_store() -> SecretStore:
    return AESGCMSecretStore()
