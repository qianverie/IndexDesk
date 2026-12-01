"""Explicit owners and closed directory layouts for complete regenerable disk caches."""
import ctypes
import os
import re
import stat
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from cleanup_coverage import CODEX_PACKAGE,ScanCoverage


def names(expr):
    return re.compile(expr, re.ASCII | re.IGNORECASE)


PROFILE = names(r"Default|Profile [1-9][0-9]*")
MOZILLA_PROFILE = names(r"[a-z0-9]{8}\.[a-z0-9_.-]{1,95}")
COMMIT = names(r"[a-f0-9]{40}")
BLOCK = names(r"index|data_[0-3]|f_[a-f0-9]{6,8}")
SIMPLE = names(r"index|[a-f0-9]{16}_(?:[01]|s)")
SHA1 = names(r"[a-f0-9]{40}")
SPECIAL = 0x400 | 0x441000  # reparse point, offline or recall-on-open/access
# Chromium blockfile IndexHeader and Simple Cache's fake index marker.
BLOCK_MAGIC = bytes.fromhex("c3ca03c1")
SIMPLE_MAGIC = bytes.fromhex("305c72a71b6dfbfc")
INDEX_HEADERS = {"http": (BLOCK_MAGIC, SIMPLE_MAGIC), "simple": (SIMPLE_MAGIC,),
                 "compiled": (SIMPLE_MAGIC,), "block": (BLOCK_MAGIC,)}
HTTP = ("网页缓存", "网页响应和配套索引整组处理。下次打开页面需要重新加载，离线时部分页面可能不可用。")
CODE = ("脚本编译缓存", "软件会重新编译脚本，首次打开可能稍慢。")
GRAPHICS = ("图形编译缓存", "图形管线缓存会重新生成，首次显示可能稍慢。")


@dataclass(frozen=True)
class Layout:
    relative: str
    format: str
    label: tuple
    marker: str


HTTP_ROOT = Layout("Cache", "http", HTTP, "Cache_Data/index")
SCRIPT_ROOTS = tuple(Layout("Code Cache/"+lang,"simple",CODE,"index") for lang in ("js","wasm"))
GPU_ROOTS = tuple(Layout(name,"block",GRAPHICS,"index") for name in
                  ("GPUCache","DawnCache","DawnGraphiteCache","DawnWebGPUCache","GrShaderCache","ShaderCache","GraphiteDawnCache"))
SESSION = (HTTP_ROOT,*SCRIPT_ROOTS,*GPU_ROOTS)
OLDER_CODE = tuple(Layout("chrome/"+lang,"simple",CODE,"index") for lang in ("js","wasm"))
FIREFOX = (Layout("cache2","firefox",HTTP,"entries"),)


@dataclass(frozen=True)
class Site:
    base: Path
    profile: re.Pattern | None
    layouts: tuple
    owner: str
    processes: tuple


class GroupSources:
    def __init__(self, local, coverage=None):
        local = Path(local)
        real = local == Path(os.environ["LOCALAPPDATA"])
        roaming = Path(os.environ["APPDATA"]) if real else local.parent/"Roaming"
        self.sites = {}
        self.issues = []
        self.coverage=coverage or ScanCoverage()
        self.fixed = {}

        def add(base,profile,layouts,owner,processes):
            site=Site(base,profile,layouts,owner,processes)
            self.sites.setdefault(base,[]).append(site)

        for folder,owner,processes in (
            ("Google/Chrome", "Google Chrome", ("chrome.exe",)),
            ("Microsoft/Edge", "Microsoft Edge", ("msedge.exe","msedgewebview2.exe")),
            ("BraveSoftware/Brave-Browser", "Brave", ("brave.exe",)),
            ("360Chrome/Chrome", "360 极速浏览器", ("360chrome.exe","360chromeX.exe")),
            ("Tencent/QQBrowser", "QQ浏览器", ("QQBrowser.exe","QQBrowserLiveup.exe","QQBrowserFix.exe")),
            ("Quark", "夸克", ("quark.exe","quark_host_client.exe","quark_pwa_launcher.exe")),
        ):
            base=local/folder/"User Data"
            add(base,PROFILE,SESSION,owner,processes)
            add(base,None,GPU_ROOTS,owner,processes)

        add(local/"Mozilla/Firefox/Profiles",MOZILLA_PROFILE,FIREFOX,"Firefox",("firefox.exe","plugin-container.exe"))
        codex=local/"Packages"/CODEX_PACKAGE/"LocalCache/Roaming/Codex/web/Codex"
        codex_hosts=("Codex.exe","codex-app-server.exe","codex-code-mode-host.exe","codex-computer-use-swift.exe",
                     "chrome.exe","msedgewebview2.exe")
        add(codex,PROFILE,SCRIPT_ROOTS+GPU_ROOTS,"Codex",codex_hosts)
        add(codex,None,GPU_ROOTS,"Codex",codex_hosts)
        # WPS keeps these CEF compiler stores next to documents, cookies and offline data.
        # Only the two language-specific leaf directories belong to the cache group.
        wps_hosts=("wps.exe","wps_host.exe","et.exe","wpp.exe","wpspdf.exe","wpscloudsvr.exe",
                   "wpscenter.exe","ksolaunch.exe","wpscef.exe","wpsrenderer.exe","wpsweb.exe",
                   "wpscloudlaunch.exe","kcef.exe","ksoqing.exe","qingbangong.exe","wpsoffice.exe")
        wps_modules=("cache","docers","globalcache","kappconnectivity","kwebwpsainewfilepanel",
                     "kwpsaidocschatpanel","photoeditlite","promeapps/cookie","yunbox","yunbox/startpage/cache")
        wps_layouts=tuple(Layout(f"{module}/{layout.relative}","compiled",CODE,"index")
                          for module in wps_modules for layout in SCRIPT_ROOTS)
        for host in ("cef","cef_high"):
            add(roaming/"kingsoft/wps/addons/data/win-i386"/host,names(r"[1-9][0-9]*"),
                wps_layouts,"WPS Office",wps_hosts)
        add(local/"Steam/htmlcache/Default",None,SESSION,"Steam",("steamwebhelper.exe","steam.exe"))
        add(local/"Battle.net/BrowserCaches",names(r"[0-9]{1,12}"),SESSION,
            "战网",("Battle.net.exe","Battle.net Launcher.exe","BlizzardBrowser.exe","Agent.exe"))
        add(roaming/"miHoYo/HYP/1_1/fedata",None,SESSION,"米哈游启动器",
            ("HYP.exe","launcher.exe","HYPHelper.exe","HYPWorker.exe","HYUpdater.exe"))
        add(roaming/"Tencent/WeGame/qbcore109/cache",names(r"qbcore_cache_browser\.exe_[0-9]{6}"),SESSION,
            "WeGame",("wegame.exe","browser.exe","minibrowser.exe","wegameweb.exe"))
        add(roaming/"Tencent/xwechat/radium/web/profiles",
            names(r"(?:game|multitab|webview)(?:_[a-f0-9]{32})?|web_shell"),SESSION,
            "微信",("Weixin.exe","WeChat.exe","WeChatAppEx.exe","WeixinAppEx.exe","WeChatApp.exe"))

        # Electron storage partitions have additional persistent databases alongside
        # their HTTP/GPU caches. Only the precise cache leaves belong to a group.
        for folder, owner, exes, partition, old_code in (
            ("Code","Visual Studio Code",("Code.exe",),None,True),
            ("Code - Insiders","VS Code Insiders",("Code - Insiders.exe",),None,True),
            ("Cursor","Cursor",("Cursor.exe",),None,True),
            ("Antigravity","Antigravity",("Antigravity.exe","Antigravity IDE.exe"),r"hub-browser-(?:[a-f0-9]{8}|anonymous)",True),
            ("Antigravity IDE","Antigravity IDE",("Antigravity.exe","Antigravity IDE.exe"),None,True),
            ("Devin","Devin",("Devin.exe",),None,True),
            ("Slack","Slack",("slack.exe",),None,False),
            ("Discord","Discord",("Discord.exe",),None,False),
            ("com.qoder.app.stable","Qoder",("Qoder.exe","Qoder Launcher.exe"),"qoder-browser",False),
            ("com.qodercn.app.stable","Qoder CN",("Qoder CN.exe","Qoder CN Launcher.exe"),"qoder-browser",False),
            ("ZCode/session","ZCode",("ZCode.exe",),"zcode-(?:coding-plan|embedded-browser|rewards)",False),
            ("CherryStudio","Cherry Studio",("Cherry Studio.exe",),"webview",False),
            ("Folia","Folia",("Folia.exe",),None,False),
            ("TapTap","TapTap",("TapTap.exe","TapTapWebHelper.exe"),"(?:cloud-game|custom-window|game-record|home-webview-page|webview-shared|webview-tag)",False),
            ("QQ","QQ",("QQ.exe","QQApp.exe","QQLauncher.exe"),r"(?:qq-browser-(?:tab|[0-9]+)|qqnt_[0-9]+|qzone-view-[0-9]+)",False),
            ("WeixinStoreAssistant","微信小店助手",("微信小店助手.exe","WeixinStoreAssistant.exe"),r"(?:loginwindow|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})",False),
            ("kirocrew-desktop","KiroCrew",("KiroCrew.exe",),"kirocrew-browser",False),
            ("@deepseek-ai/dsh-desktop","DeepSeek Harness",("DeepSeek Harness.exe",),None,False),
            ("ai.opencode.desktop","OpenCode",("OpenCode.exe",),None,False),
            ("KOOK","KOOK",("KOOK.exe","KaiHeiLa.exe"),None,False),
            ("okztwo","OKZTWO",("OKZTWO.exe",),None,False),
            ("wallscape","Wallspace",("WallspaceLauncher.exe","Wallspace.exe","electron.exe"),None,False),
        ):
            base=roaming/folder
            add(base,None,SESSION,owner,exes)
            if partition:
                add(base/"Partitions",names(partition),SESSION,owner,exes)
            if old_code:
                add(base/"CachedData",COMMIT,OLDER_CODE,owner,exes)

    def _fixed(self,path):
        drive=path.drive
        if drive not in self.fixed:
            self.fixed[drive]=bool(re.fullmatch("[A-Za-z]:",drive) and ctypes.windll.kernel32.GetDriveTypeW(path.anchor)==3)
        return self.fixed[drive]

    @lru_cache(maxsize=1024)
    def _root(self,root):
        if not root.is_absolute() or ".." in root.parts or not self._fixed(root):
            return None
        for base in root.parents:
            for site in self.sites.get(base,()):
                parts=root.relative_to(base).parts
                if site.profile:
                    if not parts or not site.profile.fullmatch(parts[0]):
                        continue
                    parts=parts[1:]
                for layout in site.layouts:
                    if Path(*parts)==Path(layout.relative):
                        return site,layout
        return None

    def group_source(self,root):
        pair=self._root(Path(root))
        if pair:
            site,layout=pair
            label,impact=layout.label
            return dict(scope="software",owner=site.owner+" "+label,impact=impact,
                        executable=site.processes[0],executables=site.processes[1:],action="cache")
        return None

    def cache_layout(self,root):
        pair=self._root(root)
        if not pair or pair[1].format=="firefox":
            return None
        return pair[1]

    def _node(self,path,directory,checks):
        try:
            info=path.lstat()
            mode_ok=stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
            if info.st_file_attributes & SPECIAL:
                for check in checks:check.issue(path,"链接、离线或云端位置已跳过")
                return False
            return mode_ok
        except (FileNotFoundError,NotADirectoryError):
            return False
        except OSError as exc:
            self.issues.append(str(path)+" · "+str(exc.strerror))
            for check in checks:check.issue(path,exc)
            return False

    def _safe_dir(self,path,checks):
        if not self._fixed(path):
            for check in checks:check.issue(path,"仅检查本地固定磁盘")
            return False
        return all(self._node(p,True,checks) for p in (*reversed(path.parents),path))

    def group_roots(self):
        self.issues.clear()
        for base,sites in self.sites.items():
            for site in sites:
                prefix="<配置目录>/" if site.profile else ""
                checks=[self.coverage.location("software",site.owner+" "+layout.label[0],base,"核验缓存目录与配套索引",
                            site.owner,prefix+layout.relative+"/"+layout.marker) for layout in site.layouts]
                if not self._safe_dir(base,checks):continue
                for check in checks:check.checked()
                profiles=[base]
                if site.profile:
                    try:
                        profiles=[p for p in base.iterdir() if site.profile.fullmatch(p.name) and self._node(p,True,checks)]
                    except OSError as exc:
                        self.issues.append(str(base)+" · "+str(exc.strerror))
                        for check in checks:check.issue(base,exc)
                        continue
                for profile in profiles:
                    for layout,check in zip(site.layouts,checks):
                        root=profile/layout.relative
                        marker=root/layout.marker
                        if self._safe_dir(marker.parent,(check,)) and self._node(marker,layout.format=="firefox",(check,)):
                            yield root,self.group_source(root)

    def group_member(self,root,path,is_dir):
        root,path=Path(root),Path(path)
        pair=self._root(root)
        if not pair or not path.is_relative_to(root):
            return False
        parts=tuple(p.casefold() for p in path.relative_to(root).parts)
        if not parts:
            return is_dir
        fmt=pair[1].format
        if fmt=="firefox":
            if is_dir:
                return parts in (("entries",),("doomed",))
            return parts in (("index",),("index.log",),("index.tmp",)) or (
                len(parts)==2 and parts[0]=="entries" and bool(SHA1.fullmatch(parts[1])))
        if fmt=="http":
            if parts[0]=="no_vary_search":
                return (len(parts)==1 if is_dir else parts in (
                    ("no_vary_search","journal.baj"),("no_vary_search","snapshot.baf")))
            if parts[0]!="cache_data":
                return False
            parts=parts[1:]
            if not parts:
                return is_dir
        if is_dir:
            return fmt!="block" and parts==("index-dir",)
        if fmt!="block" and parts==("index-dir","the-real-index"):
            return True
        if len(parts)!=1:
            return False
        return bool((fmt in ("http","block") and BLOCK.fullmatch(parts[0])) or
                    (fmt in ("http","simple","compiled") and SIMPLE.fullmatch(parts[0])))
