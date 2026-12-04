"""Build the x64 ZIP in an isolated staging directory using CPython's embedded distribution."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile


PACKAGING = Path(__file__).resolve().parent
SOURCE = PACKAGING.parent
PYTHON_ZIP = "python-3.13.17-embed-amd64.zip"
PYTHON_URL = "https://www.python.org/ftp/python/3.13.17/" + PYTHON_ZIP
PYTHON_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
APP_FILES = (
    "virtual_api.py", "virtual_index.py", "virtual_scan.py", "virtual_topics.py",
    "main.py", "desktop.py", "cleanup.py", "cleanup_sources.py", "cleanup_volumes.py", "cleanup_coverage.py",
    "cleanup_groups.py", "cleanup_group_sources.py", "organizer.py", "organizer_rules.py", "organizer_fs.py", "organizer_win32.py",
    "catalog.py", "native_index.py", "library.py", "preferences.py", "launcher_signal.py", "mutation_policy.py", "tray.py",
    "launcher_hotkey.py", "win_key.py", "window_chrome.py", "windows_shell.py", "search_recycle.py", "media_preview.py", "project_playback.py", "thumbnails.py",
    "assets.py", "projects.py", "source_projects.py", "creative_projects.py", "artwork_projects.py", "workflow_artwork.py", "workflow_sources.py", "manifest_projects.py", "project_media_tags.py", "project_image_matches.py", "project_video_matches.py", "project_video_timeline.py",
    "project_video_edits.py", "kdenlive_media.py", "blend_dependencies.py", "markdown_assets.py", "web_assets.py", "node_assets.py", "work_titles.py", "moved_applications.py",
    "windows_apps.ps1", "asset_ocr.ps1", "分类规则.json",
)


def build(output, cache):
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / PYTHON_ZIP
    if not archive.is_file():
        with urllib.request.urlopen(PYTHON_URL, timeout=90) as stream:
            payload = stream.read()
        if hashlib.sha256(payload).hexdigest() != PYTHON_SHA256:
            raise ValueError("Unexpected CPython archive checksum")
        archive.write_bytes(payload)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Invalid cached CPython archive: " + str(archive))
    subprocess.run([sys.executable, "-m", "pip", "wheel", "--disable-pip-version-check",
                    "--no-deps", "--wheel-dir", str(cache), "proxy_tools==0.1.0"], check=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as stage:
        root = Path(stage) / "IndexDesk"
        runtime = root / "runtime"
        app = root / "app"
        app.mkdir(parents=True)
        with zipfile.ZipFile(archive) as embedded:
            embedded.extractall(runtime)
        packages = runtime / "packages"
        subprocess.run([sys.executable, "-m", "pip", "--python", str(runtime / "python.exe"), "install",
                        "--disable-pip-version-check", "--no-compile", "--only-binary=:all:", "--find-links", str(cache),
                        "--target", str(packages), "-c", str(PACKAGING / "windows-constraints.txt"),
                        "-r", str(SOURCE / "requirements.txt")], check=True)
        (runtime / "python313._pth").write_text("python313.zip\n.\npackages\n../app\n", encoding="ascii")
        for name in APP_FILES:
            shutil.copy2(SOURCE / name, app / name)
        for path in (SOURCE / "interface").rglob("*"):
            if path.is_file() and path.suffix in {".html", ".js", ".css", ".ico"}:
                destination = app / path.relative_to(SOURCE)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
        shutil.copy2(PACKAGING / "独立版使用说明.txt", root / "使用说明.txt")
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(compiler), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                        "/reference:System.Windows.Forms.dll", "/win32icon:" + str(SOURCE / "interface/IndexDesk.ico"),
                        "/out:" + str(root / "IndexDesk.exe"), str(PACKAGING / "IndexDesk.cs")], check=True)
        subprocess.run([str(runtime / "python.exe"), "-B", "-c",
                        "import webview,webview.platforms.winforms,desktop,launcher_hotkey; "
                        "from pypinyin import lazy_pinyin; assert lazy_pinyin('微信')==['wei','xin']"], check=True)
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as file:
            pending = Path(file.name)
        try:
            with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as package:
                for path in sorted(root.rglob("*")):
                    if path.is_file() and "__pycache__" not in path.parts and not path.is_relative_to(packages / "bin"):
                        package.write(path, path.relative_to(root.parent))
            pending.replace(output)
        finally:
            pending.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    build(args.output.resolve(), args.cache.resolve())
