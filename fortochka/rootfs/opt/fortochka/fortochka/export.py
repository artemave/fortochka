import os
import shutil

from .system import run

TUNNEL_NAME = "fortochka"


def export(directory: str, configs: dict[str, str]) -> list[str]:
    """Write <directory>/<client>/fortochka.{conf,png}; delete directories of clients not in configs."""
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)

    removed = sorted(set(os.listdir(directory)) - set(configs))
    for entry in removed:
        path = os.path.join(directory, entry)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.remove(path)

    for name, text in configs.items():
        client_dir = os.path.join(directory, name)
        os.makedirs(client_dir, mode=0o700, exist_ok=True)
        _write_secret(os.path.join(client_dir, f"{TUNNEL_NAME}.conf"), text)
        png = os.path.join(client_dir, f"{TUNNEL_NAME}.png")
        run("qrencode", "-t", "PNG", "-o", png, stdin=text, secret=True)
        os.chmod(png, 0o600)

    return removed


def export_relay(directory: str, text: str | None) -> None:
    """Write <directory>/fortochka.conf, or delete the directory when there is no relay."""
    if text is None:
        shutil.rmtree(directory, ignore_errors=True)
        return
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    _write_secret(os.path.join(directory, f"{TUNNEL_NAME}.conf"), text)


def _write_secret(path: str, text: str) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(text)
