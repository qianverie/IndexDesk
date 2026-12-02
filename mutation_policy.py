"""Shared path policy for user-file mutations and identified cache operations."""
import os
from pathlib import Path
import re


BLOCKED = {".git", ".hg", ".svn", "node_modules", "venv", ".venv", "programdata",
           "program files", "program files (x86)", "windows", "windows.old", "windowsapps", "$recycle.bin",
           "system volume information", "steamapps", "wegameapps", "__pycache__",
           "cleanup-quarantine", "indexdesk quarantine", "everythingfilecatalog"}
SENSITIVE = {"credentials", "protect", "vault", "crypto", "localstate",
             "user data backup", "microsoftedgebackups", "login data", "cookies"}
MARKERS = (".git", ".hg", "package.json", "pyproject.toml", "Cargo.toml", "go.mod", "project.godot",
           "venv", ".venv", "pyvenv.cfg", "App/AppInfo/appinfo.ini", "PortableApps.comLauncher.ini")
PROJECT_DESCRIPTORS = (".sln", ".slnx", ".slnf", ".csproj", ".fsproj", ".vbproj",
                       ".vcproj", ".vcxproj", ".shproj", ".uproject")
PROTECTED_NAMES = {"desktop.ini", "thumbs.db", "autorun.inf", "ntuser.dat", "ntuser.ini",
                   "pagefile.sys", "hiberfil.sys", "swapfile.sys"}
INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def name_allowed(name, *, internal=False):
    return bool(name and len(name.encode("utf-16-le", errors="surrogatepass")) <= 510
                and not name.endswith((".", " ")) and not INVALID.search(name)
                and not Path(name).is_reserved() and name.casefold() not in PROTECTED_NAMES
                and name.casefold() not in BLOCKED
                and Path(name).suffix.casefold() not in {".lnk", ".url"}
                and (internal or not name.casefold().startswith(".indexdesk-")))


def path_allowed(path, *, cache=False, file=True, project=None, internal=False):
    from cleanup import win32_path

    if not re.fullmatch(r"[a-zA-Z]:", path.drive) or not path.is_absolute() or len(path.parts)<2:
        return False
    if any(not name_allowed(part, internal=internal and i==len(path.parts)-2)
           for i, part in enumerate(path.parts[1:])):
        return False
    parts = {part.casefold() for part in path.parts}
    in_appdata = "appdata" in parts or any(
        path.is_relative_to(Path(value)) for var in ("APPDATA","LOCALAPPDATA") if (value:=os.environ.get(var)))
    if in_appdata and (not cache or parts & SENSITIVE):
        return False
    for var in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        value = os.environ.get(var)
        if value and path.is_relative_to(Path(value)):
            return False
    directories = path.parents if file else (path, *path.parents)
    for directory in directories:
        if project is not None and directory == project:
            continue
        for marker in MARKERS:
            if os.path.lexists(win32_path(directory / marker)):
                return False
        # A project can acquire its first descriptor after the preview.
        try:
            with os.scandir(win32_path(directory)) as entries:
                if any(e.name.casefold().endswith(PROJECT_DESCRIPTORS) and not e.is_dir(follow_symlinks=False)
                       for e in entries):
                    return False
        except FileNotFoundError:
            continue  # An archive destination may not have been created yet.
        except OSError:
            return False
    return True


def require_path(path, **options):
    if not path_allowed(path, **options):
        raise ValueError("该路径或文件名受保护")
