"""Describe which cleanup rules actually ran. The report never grants an action ID."""
from collections import defaultdict
from dataclasses import dataclass,field
import ntpath
import re


ERROR_ORDER={"missing":0,"checked":1,"skipped":2,"failed":3,"denied":4}
CODEX_PACKAGE="OpenAI.Codex_2p2nqsd0c76g0"
PACKAGE_ID=re.compile(r"[a-z0-9.-]+_[a-z0-9]{13}![a-z0-9.\-]+",re.I|re.ASCII)


@dataclass
class Location:
    path: str
    method: str
    status: str="missing"
    patterns: set=field(default_factory=set)
    problems: list=field(default_factory=list)

    def checked(self):
        if self.status=="missing":self.status="checked"

    def issue(self,path,error):
        status=("denied" if isinstance(error,PermissionError) or getattr(error,"winerror",None)==5
                else "failed" if isinstance(error,OSError) else "skipped")
        if ERROR_ORDER[status]>ERROR_ORDER[self.status]:self.status=status
        message=f"{path} · {getattr(error,'strerror',None) or error}"
        if len(self.problems)<8 and message not in self.problems:self.problems.append(message)

    def describe(self):
        return dict(path=self.path,method=self.method,status=self.status,
                    patterns=sorted(self.patterns),problems=list(self.problems))


def app_key(title):
    name=title.casefold().strip()
    name=re.sub(r"\s*\((?:user|system|x64|x86|64-bit|32-bit)(?: [a-z-]+)?\)$","",name)
    name=re.sub(r"\s+(?:v?\d+(?:\.\d+){1,3}|\(v?\d+(?:\.\d+){1,3}\))$","",name)
    return name.removesuffix(".exe").strip()


class ScanCoverage:
    def __init__(self):
        self.locations=defaultdict(dict)
        self.products=defaultdict(set)
        self.inventory_issues=[]

    def location(self,scope,owner,root,method,product=None,pattern=None):
        places=self.locations[scope,owner]
        key=str(root),method
        if key not in places:places[key]=Location(*key)
        if pattern:places[key].patterns.add(pattern)
        if product:self.products[app_key(product)].add(owner)
        return places[key]

    def report(self,rows,registered,indexed,start_apps=()):
        counts=defaultdict(lambda:dict(eligibleBytes=0,eligibleFiles=0,reviewEntries=0,protectedEntries=0))
        for row in rows:
            if not row.get("owner") or row.get("scope") not in ("system","software"):continue
            stats=counts[row["scope"],row["owner"]]
            if row["kind"]=="cache" and row.get("id") and isinstance(row.get("allocated"),int):
                stats["eligibleBytes"]+=row["allocated"]
                stats["eligibleFiles"]+=row.get("members",1)
            elif row["kind"]=="review":stats["reviewEntries"]+=1
            else:stats["protectedEntries"]+=1
        sources=[]
        for scope,owner in sorted(self.locations.keys()|counts.keys()):
            places=self.locations.get((scope,owner),{}).values()
            stats=counts[scope,owner]
            status=max((p.status for p in places),key=ERROR_ORDER.get,default="missing")
            if ERROR_ORDER[status]<ERROR_ORDER["skipped"]:
                if stats["eligibleFiles"]:status="eligible"
                elif stats["reviewEntries"] or stats["protectedEntries"]:status="excluded"
                elif status=="checked":status="empty"
            sources.append(dict(scope=scope,owner=owner,status=status,**stats,locations=[p.describe() for p in places]))
        names={}
        target_products={}
        known_targets={"wps":(r"\office6\wps.exe","wps office"),
                       "qqbrowser":(r"\tencent\qqbrowser\qqbrowser.exe","qq浏览器")}
        def add(name,origin,package=""):
            title=name.strip()
            if not title:return
            key=("package",package.casefold()) if package else ("name",title.casefold())
            entry=names.setdefault(key,dict(name=title,package=package,origins=[],owners=[]))
            if origin not in entry["origins"]:entry["origins"].append(origin)
        for name in registered:add(name,"Windows 安装记录")
        for name,target in indexed:
            package=(target or "").split("\\")[-1] if (target or "").lower().startswith("shell:appsfolder\\") else ""
            add(name,"应用索引",package if PACKAGE_ID.fullmatch(package) else "")
            label=app_key(name)
            if label in known_targets and target and ntpath.isabs(target):
                suffix,product=known_targets[label]
                if ntpath.normpath(target).casefold().endswith(suffix):
                    target_products[label]=product
        for item in start_apps:
            package=item.get("AppID") or ""
            if PACKAGE_ID.fullmatch(package):add(item.get("Name") or "","Windows 开始菜单",package)
        aliases={"microsoft visual studio code":"visual studio code","mozilla firefox":"firefox",
                 "wechat":"微信","weixin":"微信","battle.net":"战网","chrome":"google chrome",
                 "msedge":"microsoft edge","腾讯qq":"qq","mihoyo launcher":"米哈游启动器"}
        for item in names.values():
            if item["package"]:
                family=item["package"].partition("!")[0].casefold()
                key="codex" if family==CODEX_PACKAGE.casefold() else None
            else:
                key=app_key(item["name"])
                key=target_products.get(key,aliases.get(key,key))
            item["owners"]=sorted(self.products.get(key,()))
        return dict(sources=sources,apps=sorted(names.values(),key=lambda a:a["name"].casefold()),
                    issues=list(dict.fromkeys(self.inventory_issues)))
