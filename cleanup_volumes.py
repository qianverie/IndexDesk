"""Windows-managed storage and diagnostic locations belonging to registered programs."""
import ctypes
import json
import os
import re
import stat
import winreg
from pathlib import Path
from cleanup_coverage import ScanCoverage


def fixed_path(value):
    p = Path(value)
    if not p.is_absolute() or len(p.drive) != 2 or ".." in p.parts:
        return None
    if ctypes.windll.kernel32.GetDriveTypeW(p.anchor) != 3:
        return None
    return p


def local_entry(path):
    for p in (*reversed(path.parents),path):
        info=p.lstat()
        if info.st_file_attributes & 0x441400:
            raise ValueError("链接或云端路径已跳过")
    return info


def reg_text(key,name):
    try:
        text,kind=winreg.QueryValueEx(key,name)
        if kind in (winreg.REG_SZ,winreg.REG_EXPAND_SZ):
            return os.path.expandvars(text.strip().strip('"'))
    except OSError:
        pass
    return ""


# Only offer the browser handoff for a known local installation.
BROWSER_SETTINGS = {
    "chrome": ("Google Chrome", "Google/Chrome/Application/chrome.exe", "chrome://settings/clearBrowserData"),
    "edge": ("Microsoft Edge", "Microsoft/Edge/Application/msedge.exe", "edge://settings/clearBrowserData"),
    "brave": ("Brave", "BraveSoftware/Brave-Browser/Application/brave.exe", "brave://settings/clearBrowserData"),
    "firefox": ("Firefox", "Mozilla Firefox/firefox.exe", "about:preferences#privacy"),
}


def browser_program(key):
    if key not in BROWSER_SETTINGS:
        return None
    _, relative, _ = BROWSER_SETTINGS[key]
    for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            program = fixed_path(Path(base) / relative)
            if program and program.is_file():
                return str(program)
    return None


def registered_programs(issues):
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            try:
                key=winreg.OpenKey(hive,r"Software\Microsoft\Windows\CurrentVersion\Uninstall",0,winreg.KEY_READ|view)
            except FileNotFoundError:
                continue
            except OSError as exc:
                issues.append("Windows 安装记录部分不可读 · "+str(exc));continue
            with key:
                try:count=winreg.QueryInfoKey(key)[0]
                except OSError as exc:
                    issues.append("Windows 安装记录部分不可读 · "+str(exc));continue
                for i in range(count):
                    try:
                        with winreg.OpenKey(key,winreg.EnumKey(key,i)) as record:
                            root=fixed_path(reg_text(record,"InstallLocation"))
                            title=reg_text(record,"DisplayName")
                            if not root and title=="三角洲行动":
                                uninstall=fixed_path(reg_text(record,"UninstallString"))
                                if uninstall and uninstall.name=="三角洲行动卸载.exe":
                                    root=uninstall.parent
                            if title:yield root if root and len(root.parts)>=3 else None,title
                    except FileNotFoundError:continue
                    except OSError as exc:
                        issues.append("有软件的安装记录无法读取 · "+str(exc))


class VolumeSources:
    def __init__(self,local,coverage=None):
        self.issues=[]
        self.coverage=coverage or ScanCoverage()
        self.registered=set()
        self.installs={}
        self.libraries=set()
        self.steam=None
        self.shader_parents=set()
        if Path(local)!=Path(os.environ["LOCALAPPDATA"]):
            return
        for root,title in registered_programs(self.coverage.inventory_issues):
            self.registered.add(title)
            if root:self.installs[root]=title
        for root,title in self.installs.items():
            if title!="三角洲行动":
                continue
            game=root/"DeltaForce"
            try:
                marker=root/"rail_files/rail_game_identify.json"
                info=local_entry(marker)
                if (stat.S_ISREG(info.st_mode) and info.st_size<4096 and
                    stat.S_ISREG(local_entry(game/"Binaries/Win64/DeltaForceClient-Win64-Shipping.exe").st_mode) and
                    json.loads(marker.read_text("utf-8-sig")).get("game_id")==2001918):
                    self.shader_parents.add(game/"Saved/PSOCache")
            except (FileNotFoundError,NotADirectoryError):
                continue
            except (OSError,ValueError,AttributeError) as exc:
                self.coverage.location("software","三角洲行动 · 显卡编译缓存",root,"校验游戏安装标记",title).issue(root,exc)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\Valve\Steam") as key:
                self.steam=fixed_path(reg_text(key,"SteamPath"))
        except OSError:
            pass
        try:
            steam_found=self.steam and stat.S_ISREG(local_entry(self.steam/"steam.exe").st_mode)
        except (OSError,ValueError):
            steam_found=False
        if steam_found:
            self.libraries.add(self.steam)
            config=self.steam/"steamapps/libraryfolders.vdf"
            try:
                config_stat=local_entry(config)
                if stat.S_ISREG(config_stat.st_mode) and config_stat.st_size<1024*1024:
                    for name in re.findall(r'"path"\s*"([^"]+)"',config.read_text("utf8")):
                        root=fixed_path(name.replace(chr(92)*2,chr(92)))
                        if root:self.libraries.add(root)
            except (OSError,ValueError):
                self.issues.append("Steam 库配置未读取，已检查默认库")
                self.coverage.inventory_issues.append("Steam 库配置未能读取，仅核对已发现的库。")
        else:
            self.steam=None

    @staticmethod
    def review(owner,impact):
        return {"scope":"software","owner":owner,"impact":impact,"action":"review","executable":""}

    def group_source(self,root):
        if len(root.parents)<3 or root.parent.parent.parent not in self.shader_parents:
            return None
        version,model,folder=root.parts[-3:]
        if (model.upper()!="SM6" or folder.casefold()!="dxcache" or
                not re.fullmatch(r"GameVer_[0-9]+(?:\.[0-9]+){2,4}_Adapter_[\w .()\-]+_Driver_[\w .()\-]+",version,re.I)):
            return None
        return {"scope":"software","owner":"三角洲行动 · 显卡编译缓存","action":"cache",
                "executable":"DeltaForceClient-Win64-Shipping.exe","executables":("DeltaForceClient.exe","delta_force_launcher.exe"),
                "impact":"下次启动游戏可能重新编译着色器。仅处理当前驱动缓存目录。"}

    def group_roots(self):
        for parent in self.shader_parents:
            check=self.coverage.location("software","三角洲行动 · 显卡编译缓存",parent,"按游戏与显卡版本核验","三角洲行动")
            try:
                local_entry(parent)
                check.checked()
                for version in parent.iterdir():
                    root=version/"SM6/DXCache"
                    source=self.group_source(root)
                    if source:
                        try:
                            if stat.S_ISDIR(local_entry(root).st_mode):yield root,source
                        except (FileNotFoundError,NotADirectoryError):pass
            except (FileNotFoundError,NotADirectoryError):pass
            except (ValueError,OSError) as exc:
                self.issues.append("无法完整读取游戏着色器缓存："+str(parent))
                check.issue(parent,exc)

    def match(self,path):
        name=path.name.lower()
        if self.steam and path.is_relative_to(self.steam/"appcache/httpcache") and re.fullmatch("[0-9a-f]{40}_[0-9a-f]{40}",name):
            return self.review("Steam 下载请求缓存","由 Steam 管理，供复核；不单独移除正在被客户端引用的缓存。")
        if name=="steamapp_shader_cache.parc":
            for root in self.libraries:
                parts=path.relative_to(root).parts if path.is_relative_to(root) else ()
                if len(parts)>=4 and tuple(x.lower() for x in parts[:2])==("steamapps","shadercache") and parts[2].isdecimal():
                    return self.review("Steam 游戏着色器缓存","游戏可能需要重新编译着色器。请从 Steam 管理游戏数据。")
        if path.suffix.lower()==".dmp" and path.parent.name.lower() in {"reports","completed","pending"} and path.parent.parent.name.lower()=="crashpad":
            for parent in path.parents:
                if parent in self.installs:
                    return self.review(self.installs[parent]+" 崩溃报告","包含应用诊断信息，排查故障时可能需要。")
        return None

    def _walk(self,root,check):
        try:
            if not stat.S_ISDIR(local_entry(root).st_mode):return
            check.checked()
            pending=[root]
            while pending:
                folder=pending.pop()
                try:
                    with os.scandir(folder) as files:
                        for f in files:
                            s=f.stat(follow_symlinks=False)
                            if s.st_file_attributes & 0x441400:
                                check.issue(f.path,"链接、离线或云端位置已跳过");continue
                            if stat.S_ISDIR(s.st_mode):pending.append(Path(f.path))
                            elif stat.S_ISREG(s.st_mode):yield Path(f.path)
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    self.issues.append("未读目录："+str(folder))
                    check.issue(folder,exc)
        except (FileNotFoundError,NotADirectoryError):
            pass
        except (ValueError,OSError) as exc:
            self.issues.append("未读目录："+str(root))
            check.issue(root,exc)

    def discover(self):
        folders=[(root/"steamapps/shadercache","Steam 游戏着色器缓存") for root in sorted(self.libraries)]
        if self.steam:folders.append((self.steam/"appcache/httpcache","Steam 下载请求缓存"))
        for root,owner in folders:
            check=self.coverage.location("software",owner,root,"在已登记的 Steam 库核对缓存","Steam")
            for path in self._walk(root,check):
                if self.match(path):yield path


class RecycleUsage(ctypes.Structure):
    _fields_=[("size",ctypes.c_uint32),("bytes",ctypes.c_int64),("count",ctypes.c_int64)]


def recycle_usage(drives):
    query=ctypes.windll.shell32.SHQueryRecycleBinW
    query.argtypes=[ctypes.c_wchar_p,ctypes.POINTER(RecycleUsage)]
    query.restype=ctypes.c_long
    entries,issues=[],[]
    for drive in drives:
        result=RecycleUsage();result.size=ctypes.sizeof(result)
        if query(drive+"\\",ctypes.byref(result))==0:
            entries.append({"drive":drive,"bytes":result.bytes,"count":result.count})
        else:
            issues.append(drive+" 的回收站容量未取得")
    return entries,issues
