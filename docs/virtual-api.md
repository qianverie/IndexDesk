# 全盘虚拟项目树 · 前端契约

在现有窗口调用 `window.pywebview.api` 的下列异步方法，按位置传参。「整理」工作区读取已发布的全盘快照，独立于文件库概览及可选的 Everything 来源。用户点击刷新后，界面轮询作业状态。空缓存也可以浏览、创建虚拟项目。

## 返回值

每次调用返回 `{"ok":true,"data":…}` 或 `{"ok":false,"error":{"code":"…","message":"…"}}`。错误码为 `invalid_argument`（参数、枚举、分页错误）、`not_found`（项目或已索引路径不存在）、`forbidden`（受保护的桌面动作）和 `unavailable`（系统或数据库暂不可用）。显示 message。逻辑判断使用 code。标识 ID 是不透明字符串，path 请直接回传条目的原始路径。下表中 null 是 JS 的 null，可省略尾部默认参数。

| 方法与精确参数 | 成功时的 data |
| --- | --- |
| `virtual_refresh()` | 作业状态加 `started:boolean`。立即返回。同一状态目录中的活动作业复用 jobId。 |
| `virtual_status()` | `{state,jobId,drive,counts,error}`。state 取 idle、scanning、grouping、done、failed、interrupted。drive/counts 是本次正在枚举的盘与进度。最终逐盘统计读已发布的 snapshot。 |
| `virtual_summary()` | `{snapshot,drives,types,projectCount}`。摘要分布反映当前可见条目。snapshot 报告上轮实际扫描的物理条目，两者可因隐藏操作而不同。 |
| `virtual_rules()` | `{include:string[],exclude:string[],revision:int}`。初始为两个空数组、revision 0。 |
| `virtual_save_rules(include,exclude)` | 返回保存后的完整规则。两个数组都必填，各最多 256 个本地固定盘绝对路径。修改生效需再调 virtual_refresh。 |
| `virtual_projects(filters_value=null,offset=0,limit=60)` | `{items:[{id,title,kind,pinned,total}],total,offset,limit}`。外层 total 是匹配项目数，每项 total 为匹配成员数。kind 为 engineering、topic、manual。pinned 为 0/1。 |
| `virtual_project(project_id,filters_value=null,offset=0,limit=60)` | 条目页另含 `project:{id,title,kind,pinned}`。 |
| `virtual_items(filters_value=null,offset=0,limit=60)` | 全盘条目页，含未归入项目的文件或文件夹。 |
| `virtual_types(filters_value=null)` | `[{category,total,types:[{subtype,total}]}]`。 |
| `virtual_locations(filters_value=null)` | `[{drive,total,locations:[{location,total}]}]`。 |
| `virtual_residue(days=7,filters_value=null,offset=0,limit=60)` | 条目页。仅列出已索引且修改时间早于当前时间减 days 天的 .tmp 或 .crdownload 文件。days 为 1–3650 的整数。面板可调用 locate 定位。 |
| `virtual_edit(action,project_id=null,path=null,value=null)` | `{action,projectId,path}`。创建操作返回新的 projectId。见下表。 |
| `virtual_action(action,path)` | `{action,path}`。见桌面操作说明。 |

### 筛选与分页

filters_value 为对象，键可取 keyword、drive、location、category、subtype、extension、visibility。值均为字符串，最长 256 字符。空字符串省略该条件，各条件同时生效。drive 为盘符（例如 `C:`，不区分大小写），扩展名可带点。location、category、subtype 使用树接口返回的精确标签。visibility 为 visible（默认）、hidden、all，可用 hidden 找回隐藏条目。keyword 按路径做字面子串匹配，ASCII 忽略大小写，% 与 _ 都是普通字符。项目列表也匹配项目标题，命中标题的项目按其余筛选计算成员数。无筛选时包含所有空项目。纯关键词搜索也可命中空的手动项目。无匹配盘/类目返回空集。

offset 为从零开始的条目偏移，范围 0–2147483647。limit 为 1–200。越界空页仍返回匹配总数。项目按置顶、标题、ID 排序。成员按置顶、大类、子类、名称和路径排序。同一次调用中统计和页面读取同一个快照。两次分页之间如有刷新完成或元数据变更，应重新从第一页读取。

条目页形状为 `{items,total,offset,limit,groups}`。groups 与类型树同形，统计整个筛选结果。每个条目包含 `path,name,kind,category,subtype,extension,drive,location,size,modifiedMs,projectId,hidden,pinned`。kind 为 file 或 folder，size 为逻辑字节，文件夹为 0。modifiedMs 为 Unix 毫秒，projectId 可为 null，manualAssignment 表示显式手动归入了项目，manualAssignment、hidden 与 pinned 为布尔值。七个大类为文档表格、图片视觉、音视频、业务文件夹、代码脚本、压缩与安装包、其他。细分例如表格、图片、视频、音频、文件夹，扩展名另列。来源保留原路径与盘符，并标注文档、下载、用户目录、云盘等位置。

## 元数据

| action | project_id | path | value | 行为 |
| --- | --- | --- | --- | --- |
| create | null | null | 显示名称 | 新建空项目 |
| rename | 项目 ID | null | 显示名称 | 更改虚拟标题 |
| delete | 项目 ID | null | null | 删除虚拟分组。自动项目保存删除标记，其显式分配恢复自动判定 |
| pin_project | 项目 ID | null | true / false | 置顶或取消项目置顶 |
| assign | 目标项目 ID | 条目原路径 | null | 设置该条目的唯一手动项目 |
| remove | null | 条目原路径 | null | 从项目中移出，保留“未分配”决定 |
| automatic | null | 条目原路径 | null | 撤销人工归属，恢复自动结果 |
| pin_path | null | 条目原路径 | true / false | 置顶或取消成员置顶 |
| hide | null | 条目原路径 | true / false | 隐藏或取消隐藏该条目 |

显示名为 1–120 个可显示字符。路径操作精确作用于一个文件或文件夹条目。对文件夹的操作不递归改动子条目。所有设置、显式分配、移出、置顶、隐藏及删除标记存储在应用状态目录。文件在外部改名或移动会产生新的路径身份。原路径再次出现时原决定重新生效。人工分配到的项目在其自动命名依据消失后仍可访问。取消自动项目置顶可再次调用 pin_project。

## 扫描边界与一致性

状态目录由现有 `--data-dir` 决定。清单、词干归属和路径搜索索引使用 `virtual-inventory.sqlite3` 与 `virtual-inventory-next.sqlite3` 两个槽，当前槽由设置库中事务提交的指针决定。规则与用户决定存入 `virtual-settings.sqlite3`，跨进程扫描锁使用 `virtual-job.sqlite3`。两个槽使用 SQLite WAL。刷新会暂时占用两份清单及写日志的空间，后台线程在切换后回收前一槽。长时间读取旧快照可能延迟空间回收。

Windows GetDriveTypeW 只选择 DRIVE_FIXED，从每个盘根向下枚举，包括各用户目录和数据盘。include 为空时覆盖所有固定盘。非空时收窄至列出的文件或目录子树。exclude 优先，其子树也排除。系统/程序根、AppData、回收站、卷信息目录、自身状态目录及 exclude 始终剪枝。默认在父目录枚举时跳过点目录、依赖目录和已识别的软件内部目录。运行时可根据同目录内的 Conda、Scoop、Chocolatey、Go、Android SDK、Chromium 或 Unity 布局识别。显式 include 可以经过软剪枝祖先，进入列出的子树或单个文件。列出的目录包含其后代，硬边界继续生效。枚举离线、召回标志、重解析点时直接跳过。标识文件或目录的名字本身构成工程证据，包括 worktree 的 .git 文件。工程内由最近的标识目录归属。其他业务文件夹及散落素材使用跨卷的通用名称、词干与共享前缀，抑制通用标签、日期、序号与生成名。算法不读取清单、文档或源文件内容。

每次刷新重新验证目录项的文件名、大小和修改时间，即使目录自身时间未变也能识别文件修改。复用签名相同的目录，更新改变的目录，移除本次不可见的目录。后台将已发布清单复制到备用槽，分批提交枚举结果，在该槽内重建归属与汇总。新快照就绪后，在设置库的短事务内切换当前槽。读请求固定清单和设置快照并验证作业号。中断时下次扫描从当前发布槽重新复制。旧版单库继续提供查询，首次成功刷新后使用新索引。扫描时前台可读取上一个完整快照，设置与元数据单独保存。扫描期间改规则后，旧规则那轮仍可完成，比较 revision 后再启动一轮。进程意外退出后下次查询会对照作业锁与已提交 jobId，恢复 done 或 interrupted。可重试 failed/interrupted。已发布结果一直可读。

首次成功刷新前 snapshot 为 `{drives:{},lastRefresh:null,rulesRevision:null,needsRefresh:true}`。发布后含 `jobId,lastRefresh,seconds,drives,removedDirectories,rulesRevision,needsRefresh`。lastRefresh 为带时区的 UTC ISO 字符串。needsRefresh 表示缺少快照或已保存规则与快照不同。drives 以盘符为键。各盘包含 files、folders（有业务语义的文件夹）、directories（成功枚举目录）、pruned、prunedFolders、prunedFiles、denied、vanished、errors、changed、reused、seconds。pruned 是遇到的剪枝入口数量，未展开的子树不计入。失权或消失的路径本轮不展示，人工决定仍保留。扫描期间外部进程可以更改源目录，发布反映遍历时观察到的元数据。

## 桌面操作与接入示例

仅在用户显式操作时调用。open_file 打开由 Windows 关联且属于既有可打开类型的文档或素材。open_directory 打开文件夹本身或文件的父目录。locate 在资源管理器选中条目。copy_path 使用应用剪贴板复制缓存里的原路径。打开和定位会重新校验固定盘、路径分量、条目类型及重解析/离线属性。输入须为本快照中的路径。脚本、安装程序等可以定位。扫描、分类、编辑和残留查询均在本地数据库完成。

```js
const api = window.pywebview.api
const { data: job } = await api.virtual_refresh()
// 轮询 virtual_status，状态为 done 时重新读取当前页。
const result = await api.virtual_projects({ drive: "C:", category: "文档表格" }, 0, 30)
let selected = null
if (result.ok && result.data.items.length) {
  const id = result.data.items[0].id
  const page = await api.virtual_project(id, { subtype: "表格" }, 0, 30)
  if (page.ok) selected = page.data.items[0]
}
// 在用户点击“新建并归入”时执行。
if (selected) {
  const created = await api.virtual_edit("create", null, null, "待交付")
  if (created.ok) await api.virtual_edit("assign", created.data.projectId, selected.path)
}
```

路径关键词按 SQLite 的 ASCII 小写规则编码为相邻字符对，FTS 选出候选后再次验证完整字面子串。单字符检索直接匹配路径。无条目人工调整时，项目详情采用项目汇总及有序成员索引，存在人工调整时继续按有效归属与可见性计算。

无界面命令为 `python -B main.py --virtual-refresh --data-dir <独立状态目录>`，等待后台刷新完成后输出匿名 JSON。Windows 实测脚本 `tests/measure_virtual.py <独立状态目录>` 每个进程执行一轮，使用相同状态连续执行两次即为冷建库和跨进程温刷新。[Phase 1 基线](virtual-verification.md) · [Phase 1.5 实盘结果与复现命令](virtual-phase15-verification.md)
