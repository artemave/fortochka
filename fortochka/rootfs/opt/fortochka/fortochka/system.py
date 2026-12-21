import subprocess


def run(*args: str, stdin: str | None = None, secret: bool = False) -> str:
    result = subprocess.run(args, input=stdin, capture_output=True, text=True)
    if result.returncode:
        # Tools such as awg echo the input lines they reject, which may contain keys.
        detail = "" if secret else f": {result.stderr.strip()}"
        raise RuntimeError(f"{' '.join(args[:3])} failed with exit code {result.returncode}{detail}")
    return result.stdout.strip()
