"""Offline dependency check for the Windows source launcher. Run inside .venv."""
from __future__ import annotations

from importlib import metadata, util
from pathlib import Path
import sys
import subprocess

try:
    from packaging.requirements import Requirement
except ImportError:
    from pip._vendor.packaging.requirements import Requirement

IMPORTS = {"pillow": "PIL", "opencv-python": "cv2", "python-multipart": "multipart"}
OPTIONAL_OCR = {"rapidocr", "onnxruntime"}


def check(path: Path, core: bool) -> bool:
    problems = []
    broken = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        raw = line.partition("#")[0].strip()
        if not raw:
            continue
        req = Requirement(raw)
        name = req.name.lower()
        if core and name in OPTIONAL_OCR or req.marker and not req.marker.evaluate():
            continue
        try:
            package = metadata.distribution(req.name)
            if not req.specifier.contains(package.version, prereleases=True):
                problems.append(f"{req} (installed {package.version})")
            elif util.find_spec(IMPORTS.get(name, name.replace("-", "_"))) is None:
                problems.append(f"{name} (missing files)")
                broken.append(f"{req.name}=={package.version}")
        except metadata.PackageNotFoundError:
            problems.append(str(req))
    # Required at runtime by the development watcher and WebRTC imports.
    for module in ("watchfiles", "av", "aioice"):
        if not util.find_spec(module) and not any(s.startswith(module) for s in problems):
            problems.append(module)
    if broken and "--repair" in sys.argv and sys.prefix != sys.base_prefix:
        # A partially installed package can retain .dist-info. pip considers
        # it satisfied even if the import directory is missing.
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                        "--force-reinstall", "--no-deps", *broken], check=True)
        return subprocess.call([sys.executable, __file__, str(path), "--core"]) == 0
    if problems:
        print("[Runfold] Missing or incompatible: " + ", ".join(problems))
    return not problems


if __name__ == "__main__":
    sys.exit(0 if check(Path(sys.argv[1]), "--core" in sys.argv) else 1)
