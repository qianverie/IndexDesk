"""Name-only project evidence shared by all fixed volumes."""
from collections import Counter
import hashlib
import ntpath
import re
import unicodedata

from library import BROWSE_TYPES

GROUPS = {"文档": "文档表格", "表格": "文档表格", "演示": "文档表格",
          "图片": "图片视觉", "三维与 CAD": "图片视觉", "视频": "音视频", "音频": "音视频",
          "代码": "代码脚本", "压缩文件": "压缩与安装包", "安装包": "压缩与安装包"}
# Storage containers, labels and generated basenames provide little evidence of a topic.
GENERIC = frozenset("""
app apps projects project 工作区 工作 项目 工程 workspace workspaces repos repositories data business 业务
downloads documents desktop pictures videos music users public onedrive 下载 文档 桌面 图片 视频 音乐
资料 素材 其他 临时 备份 文件 文件夹 新建文件夹 未命名 项目 订单 报表 明细 合同 文稿 照片 截图 表格 副本
new folder untitled file files document documents image images img photo photos dsc screenshot
scan scans copy draft final report reports invoice order orders export exports backup assets media shared
code src source sources lib lib64 libs bin tests test docs examples packages build archive archives resources
config include scripts samples release releases template templates output default personal clients clients' work
readme license index main changelog package requirements setup notes utils util core extensions plugins
modules module components static image icons fonts locale locales en en-us zh-cn share tags logs log
debug tools tool project files folder folders the and annual monthly quarterly summary overview unnamed
新建 归档 默认 版本 复制 备份资料 临时文件 新建文档 清单 列表 汇总 月度 年度 总表
""".split())
TAIL = re.compile(
    r"(?:[\s_.()（）-]*(?:v(?:er(?:sion)?)?\s*\d+(?:[.-]\d+)*|(?:19|20)\d{2}(?:[-_.年]\d{1,2})*月?日?"
    r"|\d{1,2}月.*|\d+|(?:第?\d+[版稿])|(?:final|draft|copy|rev)\s*\d*|最终版|修订版|最新版|副本))[\s)）]*$", re.I)
SEPARATORS = re.compile(r"[\s_.()[\]（）【】\-]+")
CJK = re.compile(r"[\u3400-\u9fff]")
GENERATED = re.compile(r"(?:[0-9a-f]{12,}|[0-9a-f]{8}(?:-[0-9a-f]+){2,}|(?:img|dsc|pict|pxl|screenshot|scan|file|image)[ _-]*\d.*)", re.I)
GENERIC_CJK = re.compile("(?:" + "|".join(sorted((w for w in GENERIC if CJK.search(w)), key=len, reverse=True)) + ")+")


def classify(name):
    ext = ntpath.splitext(name)[1][1:].lower()
    subtype = BROWSE_TYPES.get(ext, "其他")
    return GROUPS.get(subtype, "其他"), subtype, ext


def informative(title):
    words = SEPARATORS.split(title.casefold())
    if not title or title.startswith(".") or GENERATED.fullmatch(title) or GENERIC_CJK.fullmatch(title):
        return False
    if not any(w and w not in GENERIC and any(c.isalpha() for c in w) for w in words):
        return False
    return (len(CJK.findall(title)) >= 2 or sum(c.isalpha() for c in title) >= 3)


def stem(name):
    title = unicodedata.normalize("NFKC", name).strip()
    title = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", title)
    if re.fullmatch(r"[A-Z]{1,4}[-_]?\d{2,}", title):
        return ""
    if not informative(title):
        return ""
    while True:
        short = TAIL.sub("", title).strip(" -_.()")
        if short == title or not informative(short):
            break
        title = short
    if re.fullmatch(r"(?i)(?:v(?:er(?:sion)?)?|rev|第)?[\W\d_]+[版稿年月日]*", title):
        return ""
    if not informative(TAIL.sub("", title).strip(" -_.()")):
        return ""
    return title if informative(title) else ""


def prefix(left, right):
    """Accept complete Latin tokens or an independently distinctive CJK prefix."""
    n = 0
    for a, b in zip(left, right):
        if a != b:
            break
        n += 1
    raw = left[:n]
    if raw and raw[-1].isascii() and raw[-1].isalnum():
        if any(n < len(s) and s[n].isascii() and s[n].isalnum() for s in (left, right)):
            raw = re.sub(r"[a-z0-9]+$", "", raw)
    title = raw.strip(" -_.")
    if not informative(title) or (CJK.search(title) and len(title) < 3 and title not in (left, right)):
        return ""
    return title


def _hashed_id(kind, key):
    return kind + "-" + hashlib.sha256(key.encode("utf8")).hexdigest()[:32]


def engineering_key(path):
    drive, tail = ntpath.splitdrive(path.replace("/", "\\"))
    return (drive.upper() if len(drive)==2 and drive.endswith(":") else drive) + tail


def project_id(kind, key):
    # Separate new roots from all historical IDs, including orphaned manual
    # assignments whose original anchor was absent at the time of migration.
    identity = "exact-root\0" + engineering_key(key) if kind == "engineering" else key.casefold()
    return _hashed_id(kind, identity)


def remember_engineering_ids(db):
    # Capture the last published spelling before incremental scanning removes
    # any old items. Carry these bindings across later disappearance/reentry.
    columns = {r[1] for r in db.execute("PRAGMA table_info(engineering_identity)")}
    if "exact_root" in columns:
        return
    if columns:
        # Prior root keys had already lost spelling. Only the published
        # inventory can prove which actual root owned a historical ID.
        db.execute("DROP TABLE engineering_identity")
    db.execute("CREATE TABLE engineering_identity(exact_root TEXT PRIMARY KEY, pid TEXT UNIQUE)")
    for pid, root in db.execute("""SELECT project_id,min(engineering) FROM item
            WHERE engineering<>'' GROUP BY project_id HAVING count(DISTINCT engineering)=1"""):
        historical = (_hashed_id("engineering", root.casefold()),
                      _hashed_id("engineering", "root\0" + ntpath.normcase(root)))
        if pid in historical:
            db.execute("INSERT INTO engineering_identity VALUES (?,?)", (engineering_key(root), pid))


def build_projects(db):
    """Resolve observed stems once per snapshot, independently of directory ordering."""
    records = list(db.execute("""
        SELECT seed, count(*), sum(kind='folder'), count(DISTINCT directory) FROM item
        WHERE engineering='' AND seed<>'' GROUP BY seed
    """))
    labels = {}
    counts = {}
    spread = Counter()
    for seed, count, folder, directories in records:
        key = seed.casefold()
        spread[key] += directories
        labels.setdefault(key, seed)
        old_count, old_folder = counts.get(key, (0, 0))
        counts[key] = old_count + count, folder + old_folder
    keys = sorted(labels)
    supported = set()
    for left, right in zip(keys, keys[1:]):
        shared = prefix(left, right)
        if shared:
            supported.add(shared)
    repeated_tokens = {key for key, (_, folders) in counts.items() if folders > 1
                       and not CJK.search(key) and len(SEPARATORS.split(key)) == 1}
    supported.difference_update(repeated_tokens)
    # Adjacent pairs establish evidence across the entire sorted name range.
    breadth = Counter()
    for key in keys:
        for n in range(2, len(key)+1):
            if key[:n] in supported:
                breadth[key[:n]] += 1
    mapping = []
    for seed, _, folder, _ in records:
        key = seed.casefold()
        # A lone common token or a widely reused basename has insufficient
        # evidence to link unrelated containers. Keep more specific phrases.
        candidates = [key[:n] for n in range(2, len(key)+1) if key[:n] in supported
                      and (n == len(key) or prefix(key[:n], key) == key[:n])]
        # An observed, distinctive folder is independent evidence for its
        # theme even when many deliverables have different suffixes.
        anchors = [s for s in candidates if counts.get(s, (0, False))[1] and spread[s] <= 3
                   and (len(CJK.findall(s)) >= 3 or len(SEPARATORS.split(s)) >= 2)]
        matches = [s for s in candidates if breadth[s] <= 12 and spread[s] <= 8
                   and (len(CJK.findall(s)) >= 3 or len(SEPARATORS.split(s)) >= 2
                        or len(s) >= 6 and s in labels)]
        match = min(anchors, key=len) if anchors else max(matches, key=len, default="")
        # Repeated single-token folder names alone do not identify a shared
        # owner for their entire descendant trees.
        if key in repeated_tokens:
            continue
        if not match and spread[key] <= 8 and (counts[key][0] >= 2 or folder):
            if len(key) >= 5 or len(CJK.findall(key)) >= 3 or folder and spread[key] == 1:
                match = key
        if match:
            mapping.append((seed, project_id("topic", match), labels.get(match, seed[:len(match)])))
    db.execute("CREATE TEMP TABLE topic(seed TEXT PRIMARY KEY, pid TEXT, title TEXT)")
    db.executemany("INSERT INTO topic VALUES (?,?,?)", mapping)
    db.execute("DELETE FROM project")
    db.execute("""INSERT OR IGNORE INTO project
        SELECT pid,title,'topic',0 FROM topic ORDER BY title""")
    engineering = list(db.execute("SELECT DISTINCT engineering FROM item WHERE engineering<>''"))
    db.execute("CREATE TEMP TABLE engineering(root TEXT PRIMARY KEY, pid TEXT)")
    for root, in engineering:
        row = db.execute("SELECT pid FROM engineering_identity WHERE exact_root=?",
                         (engineering_key(root),)).fetchone()
        pid = row[0] if row else project_id("engineering", root)
        db.execute("INSERT INTO engineering VALUES (?,?)", (root, pid))
        db.execute("INSERT INTO project VALUES (?,?,'engineering',0)", (pid, ntpath.basename(root) or root))
    db.execute("""WITH owners AS MATERIALIZED (
        SELECT i.rowid AS r,coalesce(e.pid,t.pid,a.pid,'') AS pid FROM item i
        LEFT JOIN engineering e ON i.engineering=e.root
        LEFT JOIN topic t ON i.seed=t.seed LEFT JOIN topic a ON i.anchor=a.seed)
        UPDATE item SET project_id=o.pid FROM owners o
        WHERE item.rowid=o.r AND item.project_id<>o.pid""")
    db.execute("UPDATE project SET total=(SELECT count(*) FROM item WHERE project_id=project.id)")
    db.execute("DELETE FROM project WHERE total=0")
