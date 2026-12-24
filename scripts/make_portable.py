"""Stage a Windows onedir build from a clean PyInstaller output, with no user profile."""
import argparse
import importlib.metadata
import shutil
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = "InterviewCopilotPractice"
QT_KEEP = {
    "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "QtCore.pyd", "QtGui.pyd",
    "QtWidgets.pyd", "pyside6.abi3.dll", "plugins/platforms/qwindows.dll",
    "plugins/styles/qmodernwindowsstyle.dll", "plugins/imageformats/qico.dll",
    "plugins/imageformats/qjpeg.dll", "plugins/imageformats/qwebp.dll",
}
CRT = {"msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll"}


def include(relative):
    name = relative.name.lower()
    if name.startswith(("api-ms-win-", "opencv_videoio_ffmpeg")) or name == "ucrtbase.dll":
        return False
    if name in CRT or relative.suffix.lower() in {".lib", ".h", ".pdb", ".pyc", ".log"}:
        return False
    if relative.parts[0] == "PySide6":
        return relative.relative_to("PySide6").as_posix() in QT_KEEP
    if relative.parts[0] == "qtawesome":
        return relative.name in {"phosphor-1.3.0.ttf", "phosphor-charmap-1.3.0.json"}
    if relative.parts[0] == "pymupdf" and ("mupdf-devel" in relative.parts or name.endswith(".onnx")):
        return False
    return True


def stage(build, destination):
    if destination.exists():
        raise FileExistsError("Use a new staging directory.")
    internal = build / "_internal"
    destination.mkdir(parents=True)
    shutil.copyfile(build / (PROGRAM + ".exe"), destination / (PROGRAM + ".exe"))
    # Ignore stale native code left in a reused NumPy environment by old wheels.
    numpy_libs = {Path(f).name for f in importlib.metadata.files("numpy")
                  if Path(f).parent.name.lower() == "numpy.libs"}
    if not numpy_libs:
        raise RuntimeError("Required NumPy wheel manifest missing")
    for source in internal.rglob("*"):
        relative = source.relative_to(internal)
        if relative.parts[0].lower() == "numpy.libs" and source.name not in numpy_libs:
            continue
        if not source.is_file() or not include(relative):
            continue
        if source.is_symlink() or not source.resolve().is_relative_to(internal.resolve()):
            raise ValueError("Unexpected linked file in build.")
        target = destination / "_internal" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    # Use the original app-local runtime files distributed with the PySide6 wheel.
    for filename in sorted(CRT):
        shutil.copyfile(internal / "PySide6" / filename, destination / "_internal" / filename)
    for filename in QT_KEEP:
        if not (destination / "_internal" / "PySide6" / filename).is_file():
            raise FileNotFoundError(filename)
    for filename in ("LICENSE", "SECURITY.md", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(ROOT / filename, destination / filename)
    text = (ROOT / "docs/WINDOWS.md").read_text(encoding="utf-8")
    (destination / "START-HERE.txt").write_text(text, encoding="utf-8-sig")


def archive(folder, notices, zip_path):
    if not (notices / "QT-NOTICES.md").is_file() or not (notices / "licenses").is_dir():
        raise ValueError("Supply reviewed licenses and corresponding source directions.")
    with zipfile.ZipFile(zip_path, mode="x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as package:
        for origin, prefix in ((folder, ""), (notices, "notices/")):
            for path in sorted(origin.rglob("*")):
                if not path.is_file():
                    continue
                if path.is_symlink() or not path.resolve().is_relative_to(origin.resolve()):
                    raise ValueError("Linked release input")
                relative = path.relative_to(origin)
                if path.suffix.lower() in {".db", ".sqlite3", ".gguf", ".wav", ".key", ".pem", ".log"}:
                    if prefix or relative.as_posix() != "_internal/certifi/cacert.pem":
                        raise ValueError("Data files are forbidden in this package")
                    # 只允许本次构建所用 Certifi 原始公共根证书集合。
                    import certifi
                    data = path.read_bytes()
                    if data != Path(certifi.where()).read_bytes() or b"PRIVATE KEY" in data:
                        raise ValueError("Unexpected certificate bundle")
                package.write(path, "InterviewCopilot/" + prefix + relative.as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, default=ROOT / "dist" / PROGRAM)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--notices", type=Path)
    parser.add_argument("--zip", type=Path)
    args = parser.parse_args()
    if bool(args.notices) != bool(args.zip):
        parser.error("--notices and --zip must be supplied together")
    stage(args.build, args.stage)
    if args.zip:
        archive(args.stage, args.notices, args.zip)
