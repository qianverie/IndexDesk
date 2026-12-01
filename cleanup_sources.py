"""Identify named Windows cleanup sources using known roots and relative file layouts."""
import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat

from cleanup_volumes import VolumeSources
from cleanup_group_sources import GroupSources
from cleanup_coverage import ScanCoverage


def pattern(text):
    return re.compile(text, re.IGNORECASE | re.ASCII)


PROFILE = pattern(r"Default|Profile [0-9]+")
PRIVATE_PROFILE = pattern(r"[a-z0-9][a-z0-9_. -]{0,120}")
CACHE_ENTRY = pattern(r"index|data_[0-3]|f_[0-9a-f]{6,8}|[0-9a-f]{16}_(?:[01]|s)")
SIMPLE_ENTRY = pattern(r"index|[0-9a-f]{16}_(?:[01]|s)")
DX_FILE = pattern(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}(?:_VEN_[a-z0-9&_=]+)?\.dxcache")
AMD_FILE = pattern(r"(?:[a-f0-9]{32}|[a-f0-9]{8,16}(?:\.[a-f0-9]{1,16}){3,6})\.parc")
PACKAGE_ARCHIVE = pattern(r"electron-v[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z0-9.-]+)?-win32-(?:x64|ia32|arm64)\.zip")
# NuGet's CachingUtility.ComputeHash for https://api.nuget.org/v3/index.json.
NUGET_PUBLIC_FEED = "670c1461c29885f9aa22c281d8b7da90845b38e4$ps_api.nuget.org_v3_index.json"
NUGET_ID = r"[a-z0-9](?:[a-z0-9_.-]{0,98}[a-z0-9])?"
NUGET_VERSION = r"[0-9]+(?:\.[0-9]+){2,3}(?:-[a-z0-9]+(?:[.-][a-z0-9]+)*)?"
NUGET_RESPONSE = pattern(rf"(?:nupkg_{NUGET_ID}\.{NUGET_VERSION}|list_{NUGET_ID})\.dat")
NUGET_HOSTS = ("nuget.exe", "devenv.exe", "msbuild.exe", "servicehub.host.dotnet.x64.exe",
               "servicehub.host.clr.x86.exe", "servicehub.host.clr.x64.exe")
UNSAFE_ATTR = 0x400 | 0x441000  # links, offline and recall-on-open/access
WEB_IMPACT = "网页内容和索引配套保存。请在所属软件中统一清理，之后首次加载可能变慢。"
GPU_IMPACT = "显卡会重新生成缓存，首次运行游戏或 3D 应用可能短暂卡顿。"
PKG_IMPACT = "来自 NuGet.org 的公开下载或版本查询缓存；下次还原可能需要联网，离线开发时建议保留。"


@dataclass(frozen=True)
class Rule:
    root: Path
    directories: tuple
    leaf: re.Pattern
    scope: str
    owner: str
    impact: str
    executable: str
    action: str
    executables: tuple

    def attributes(self):
        return dict(scope=self.scope, owner=self.owner, impact=self.impact,
                    executable=self.executable, action=self.action, executables=self.executables)

    def accepts(self, parts):
        if len(parts) != len(self.directories) + 1 or not self.leaf.fullmatch(parts[-1]):
            return False
        for expected, name in zip(self.directories, parts):
            if isinstance(expected, str):
                if name.casefold() != expected.casefold():
                    return False
            elif not expected.fullmatch(name):
                return False
        # pip's five hash directories repeat the first five characters of its cache key.
        if self.owner == "pip 下载缓存":
            return "".join(parts[:5]).lower() == parts[-1][:5].lower()
        return True


class SourceRules:
    def __init__(self, local):
        self.local = Path(local)
        live = self.local == Path(os.environ["LOCALAPPDATA"])
        parent = self.local.parent
        roaming = Path(os.environ["APPDATA"]) if live else parent/"Roaming"
        windows = Path(os.environ["SystemRoot"]) if live else parent/"Windows"
        program_data = Path(os.environ["ProgramData"]) if live else parent/"ProgramData"
        self.rules = {}
        self.issues = []
        self.coverage = ScanCoverage()
        self.volumes = VolumeSources(local,self.coverage)
        self.groups = GroupSources(local,self.coverage)
        self._drives = {}
        self._add(self.local/"D3DSCache", (pattern("[a-f0-9]{16}"),), DX_FILE,
                  "system", "DirectX 着色器缓存", GPU_IMPACT)
        for folder in ("DxCache", "DX9Cache", "DxcCache", "VkCache", "OglCache"):
            self._add(self.local/"AMD"/folder, (), AMD_FILE, "system", "AMD 显卡着色器缓存", GPU_IMPACT)
        explorer_cache = self.local/"Microsoft/Windows/Explorer"
        cache_shape = r"(?:[0-9]{2,4}|custom_stream|exif|idx|sr|wide|wide_alternate)\.db"
        for prefix,label in (("thumbcache","Windows 缩略图缓存"),("iconcache","Windows 图标缓存")):
            self._add(explorer_cache,(),pattern(prefix+"_"+cache_shape),"system",label,
                      "资源管理器维护的共享数据库。使用中会受保护。", "explorer.exe","review")
        self._add(windows/"SoftwareDistribution/Download",(),pattern("[a-f0-9]{40}|[a-f0-9]{64}"),
                  "system","Windows 更新下载","Windows 更新可能仍需安装或校验这些内容。",action="protect")
        installer_dir=pattern(r"\{[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\}(?:v[0-9.\-]+)?")
        for depth in ((installer_dir,), (installer_dir,"Installers")):
            self._add(program_data/"Package Cache",depth,pattern(r".+\.(?:msi|msp|exe|cab)"),
                      "system","安装程序修复缓存","卸载、修复或更新已安装组件可能需要原始安装包。",action="protect")
        programs_x86=Path(os.environ.get("ProgramFiles(x86)",os.environ["ProgramFiles"])) if live else parent/"Program Files (x86)"
        self._add(programs_x86/"Google/GoogleUpdater/crx_cache",(),pattern(r"[a-f0-9]{64}|metadata\.json"),
                  "software","Google 更新包","由更新程序管理，可能仍用于安装、修复或回退。",action="protect")
        for root, owner, exts in (
            (self.local/"Temp", "用户临时文件", r".+\.tmp"),
            (windows/"Temp", "Windows 临时文件", r".+\.tmp"),
            (self.local/"CrashDumps", "应用崩溃转储", r".+\.dmp"),
            (windows/"Minidump", "Windows 蓝屏转储", r".+\.dmp"),
            (windows/"Logs/CBS", "Windows 组件维护日志", r"CBS\.log|CbsPersist_[0-9]+\.(?:log|cab)"),
            (windows/"Logs/DISM", "Windows 映像维护日志", r"dism\.log(?:\.bak)?"),
        ):
            self._add(root, (), pattern(exts), "system", owner,
                      "临时作业或故障排查可能仍需该文件，仅供复核。", action="review")
        for base in (program_data, self.local):
            for sub in ("ReportArchive", "ReportQueue"):
                self._add(base/"Microsoft/Windows/WER"/sub, (pattern(r"(AppCrash|NonCritical|Critical|Kernel|AppHang)_.+"),),
                          pattern(r"Report\.wer|WERInternalMetadata\.xml|.+\.(?:dmp|mdmp|hdmp)"),
                          "system", "Windows 错误报告", "系统可能仍需提交报告或排查故障，仅供复核。", action="review")

        for owner, directory, exe in (
            ("Google Chrome","Google/Chrome","chrome.exe"), ("Microsoft Edge","Microsoft/Edge","msedge.exe"),
            ("Brave","BraveSoftware/Brave-Browser","brave.exe"), ("360 极速浏览器","360Chrome/Chrome","360chrome.exe"),
        ):
            self._chromium(self.local/directory/"User Data", (PROFILE,), owner, exe)
        firefox = self.local/"Mozilla/Firefox/Profiles"
        for dirs, leaf in (
            ((PRIVATE_PROFILE, "cache2", "entries"), pattern("[a-f0-9]{40}")),
            ((PRIVATE_PROFILE, "cache2"), pattern(r"index(?:\.log|\.tmp)?")),
        ):
            self._add(firefox, dirs, leaf, "software", "Firefox 网页缓存", WEB_IMPACT, "firefox.exe", "review")
        for root, owner, exe in (
            (roaming/"Code", "Visual Studio Code","code.exe"), (roaming/"Code - Insiders","VS Code Insiders","code - insiders.exe"),
            (roaming/"Cursor","Cursor","cursor.exe"), (roaming/"Discord","Discord","discord.exe"),
            (roaming/"Slack","Slack","slack.exe"), (roaming/"com.qoder.app.stable","Qoder","qoder.exe"),
            (roaming/"com.qodercn.app.stable","Qoder CN","qoder cn.exe"), (roaming/"ZCode/session","ZCode","zcode.exe"),
            (self.local/"Steam/htmlcache/Default","Steam","steamwebhelper.exe"),
        ):
            self._chromium(root, (), owner, exe)
        pip_root = self.local/"pip/cache"
        npm_root = self.local/"npm-cache"
        nuget_root = self.local/"NuGet/v3-cache"
        if live:
            pip_root = self._configured("PIP_CACHE_DIR", pip_root)
            npm_root = self._configured("npm_config_cache", npm_root)
            nuget_root = self._configured("NUGET_HTTP_CACHE_PATH", nuget_root)
            for root,variable,owner in ((pip_root,"PIP_CACHE_DIR","pip 下载缓存"),
                                        (npm_root,"npm_config_cache","npm 下载缓存"),
                                        (nuget_root,"NUGET_HTTP_CACHE_PATH","NuGet.org 下载缓存")):
                if root is None:
                    self.coverage.location("software",owner,variable,"自定义缓存位置",owner.rsplit(" ",1)[0]).issue(variable,"位置超出可核验范围")
        if pip_root:
            self._add(pip_root/"http-v2", (pattern("[a-f0-9]"),)*5,
                      pattern(r"[a-f0-9]{56}(?:\.body)?"), "software","pip 下载缓存",
                      "下载内容与缓存记录成对保存，可通过 pip 的缓存管理命令成组清理。",action="review")
        if npm_root:
            self._add(npm_root/"_cacache/content-v2/sha512",(pattern("[a-f0-9]{2}"),)*2,
                      pattern("[a-f0-9]{124}"), "software","npm 下载缓存",
                      "下载内容由 npm 缓存索引管理，建议用 npm 自带的工具检查或清理。","node.exe",action="review")
        # Public registry responses are independent JSONL documents. Exclude the
        # package store, private registry metadata and project-local offline mirrors.
        for version,registry in (("v11","registry.npmjs.org"),("v12","https%3A+registry.npmjs.org")):
            for branch in ("metadata","metadata-full"):
                root=self.local/"pnpm-cache"/version/branch/registry
                self._add(root,(),pattern(r"[a-z0-9][a-z0-9._-]{0,180}\.jsonl"),
                          "software","pnpm 公共软件包元数据","仅清理 npm 公共源的非作用域包版本查询缓存，下次查询需要联网。",
                          "pnpm.exe",executables=("node.exe",))
        if nuget_root:
            self._add(nuget_root/NUGET_PUBLIC_FEED, (), NUGET_RESPONSE, "software", "NuGet.org 下载缓存",
                      PKG_IMPACT, "dotnet.exe", executables=NUGET_HOSTS)
        for dirs in ((),(pattern("[a-f0-9]{64}"),)):
            self._add(self.local/"electron/Cache", dirs, PACKAGE_ARCHIVE, "software","Electron 运行时下载缓存",
                      "构建工具可能使用自定义镜像。请先核实来源和离线构建需求，再由构建工具清理。","node.exe","review")

    @staticmethod
    def _configured(name, fallback):
        value = os.environ.get(name)
        if not value:
            return fallback
        path = Path(value)
        if not path.is_absolute() or len(path.parts)<2 or ".." in path.parts or not re.fullmatch("[a-zA-Z]:",path.drive):
            return None
        # Do not follow a cache override into another Windows user profile.
        profile = Path(os.environ["USERPROFILE"])
        if path.is_relative_to(profile.parent) and not path.is_relative_to(profile):
            return None
        return path

    def _add(self, root, dirs, leaf, scope, owner, impact, executable="", action="cache", executables=()):
        drive = root.drive
        if drive not in self._drives:
            self._drives[drive] = bool(re.fullmatch("[a-zA-Z]:", drive) and
                                       ctypes.windll.kernel32.GetDriveTypeW(root.anchor)==3)
        if self._drives[drive]:
            rule = Rule(root,dirs,leaf,scope,owner,impact,executable,action,executables)
            self.rules.setdefault(root,[]).append(rule)
        else:
            self.coverage.location(scope,owner,root,"限定目录和文件名").issue(root,"仅检查本地固定磁盘")

    def _chromium(self, root, prefix, name, exe):
        script_impact = "编译后的脚本与索引配套保存，请在所属软件中统一清理。"
        for dirs, leaf, owner, impact in (
            (("Cache", "Cache_Data"), CACHE_ENTRY, name+" 网页缓存", WEB_IMPACT),
            (("Code Cache", "js"), SIMPLE_ENTRY, name+" 脚本编译缓存", script_impact),
            (("Code Cache", "wasm"), SIMPLE_ENTRY, name+" 脚本编译缓存", script_impact),
        ):
            self._add(root, prefix+dirs, leaf, "software", owner, impact, exe, "review")
            self._add(root, prefix+dirs+("index-dir",), pattern("the-real-index"), "software",
                      owner, impact, exe, "review")

    def match(self, path):
        path = Path(path)
        if ".." in path.parts or not path.is_absolute() or not re.fullmatch("[a-zA-Z]:",path.drive):
            return None
        for root in path.parents:
            for rule in self.rules.get(root,()):
                if rule.accepts(path.relative_to(root).parts):
                    return rule.attributes()
        return self.volumes.match(path)

    def group_roots(self):
        yield from self.volumes.group_roots()
        yield from self.groups.group_roots()

    def group_source(self,root):
        return self.groups.group_source(root) or self.volumes.group_source(root)

    def group_member(self,root,path,is_dir):
        if self.volumes.group_source(root):
            if root==path:
                return is_dir
            return not is_dir and path.parent==root and bool(AMD_FILE.fullmatch(path.name))
        return self.groups.group_member(root,path,is_dir)

    def _issue(self,path,error):
        self.issues.append(f"{path} · {error.strerror or '读取失败'}")

    def _directory(self, path, checks):
        try:
            s = path.lstat()
            if s.st_file_attributes & UNSAFE_ATTR:
                for check in checks:check.issue(path,"链接、离线或云端位置已跳过")
                return False
            return stat.S_ISDIR(s.st_mode)
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError as error:
            self._issue(path,error)
            for check in checks:check.issue(path,error)
            return False

    def _walk(self, rule, directory, check, depth=0):
        if depth<len(rule.directories) and isinstance(rule.directories[depth],str):
            target = directory/rule.directories[depth]
            if self._directory(target,(check,)):
                yield from self._walk(rule,target,check,depth+1)
            return
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if depth<len(rule.directories):
                        if rule.directories[depth].fullmatch(entry.name):
                            child=Path(entry.path)
                            if self._directory(child,(check,)):
                                yield from self._walk(rule,child,check,depth+1)
                    elif rule.leaf.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                        path=Path(entry.path)
                        if rule.accepts(path.relative_to(rule.root).parts):
                            yield path
        except (FileNotFoundError, NotADirectoryError):
            pass  # The application removed this cache while scanning.
        except OSError as error:
            self._issue(directory,error)
            check.issue(directory,error)

    def discover(self):
        self.issues.clear()
        for root,rules in self.rules.items():
            checks=[]
            for rule in rules:
                pattern="/".join([*(d if isinstance(d,str) else "<匹配目录>" for d in rule.directories),rule.leaf.pattern])
                product=rule.owner.rsplit(" ",1)[0] if rule.scope=="software" else None
                checks.append(self.coverage.location(rule.scope,rule.owner,root,"限定目录和文件名",product,pattern))
            if not all(self._directory(directory,checks) for directory in (*reversed(root.parents),root)):
                continue
            for rule,check in zip(rules,checks):
                check.checked()
                yield from self._walk(rule,root,check)
        yield from self.volumes.discover()
        self.issues.extend(self.volumes.issues)
        self.issues.extend(self.groups.issues)
