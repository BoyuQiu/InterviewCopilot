"""Install pinned dependencies in the current user's isolated Windows environment."""
import argparse
from importlib import metadata
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = ROOT / "requirements.txt"


def check_python():
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise SystemExit("Install 64-bit Python 3.12 for Windows, then run install.bat again.")


def matches():
    for line in REQUIREMENTS.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, expected = line.partition("==")
        if not name or not expected:
            raise SystemExit("All packages in requirements.txt must have an exact version.")
        try:
            if metadata.version(name) != expected:
                return False
        except metadata.PackageNotFoundError:
            return False
    return True


def prepare():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index-url", default="https://pypi.org/simple")
    args = parser.parse_args()
    check_python()
    target = Path(os.environ["LOCALAPPDATA"]) / "InterviewCopilot" / "venv"
    python = target / "Scripts" / "python.exe"
    if not REQUIREMENTS.is_file():
        raise SystemExit("Missing requirements.txt. Extract the entire source archive first.")
    if not python.is_file():
        print("Creating the Python 3.12 environment...", flush=True)
        subprocess.run([sys.executable, "-I", "-m", "venv", str(target)], check=True)
    if Path(sys.executable).resolve() != python.resolve():
        # All installation and validation must run inside the application environment.
        return subprocess.call([str(python), "-I", str(Path(__file__).resolve()), *sys.argv[1:]])
    if sys.prefix == sys.base_prefix or Path(sys.prefix).resolve() != target.resolve():
        raise SystemExit("Invalid application environment. Check the Python installation.")
    pip = [str(python), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull)
    if not matches():
        subprocess.run([*pip, "install", "--index-url", args.index_url, "--only-binary=:all:",
                        "--requirement", str(REQUIREMENTS)], env=env, check=True)
        if not matches():
            raise SystemExit("Installed versions do not match requirements.txt.")
    subprocess.run([*pip, "check"], env=env, check=True)
    subprocess.run([str(python), "-I", "-c",
                    "import PySide6.QtWidgets, qtawesome, pymupdf, docx, numpy, soxr, "
                    "sherpa_onnx, pyaudiowpatch, psutil, requests, PyInstaller, rapidocr_onnxruntime, cv2, PIL"],
                   check=True)
    print("Dependencies verified. Language and speech models are optional downloads.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(prepare())
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
