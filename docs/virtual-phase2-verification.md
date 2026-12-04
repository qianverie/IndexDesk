# 全盘虚拟项目树 Phase 2 验收记录

2026-12-04，在 Windows 上从干净的 `feat/indexdesk-virtual-all-drive` 工作树验证，基点为 `747e503764db8ccc9f54c8c955b1c1e8e4a650b1`。工作树路径为 `C:/Users/11573/orca/workspaces/indexdesk/indexdesk-virtual-all-drive`。

## 执行结果

| 验证 | 通过 | 失败 | 错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: |
| 完整 unittest 发现，共 185 项 | 179 | 0 | 0 | 6 |
| 四个独立的无头 Edge 前端脚本，按脚本计 | 4 | 0 | 0 | 0 |

unittest 的 6 项条件跳过中，2 项需要第二块本地实体卷，4 项需要当前运行环境可找到的 FFmpeg 和 FFprobe。运行器现在使用已安装的可选 Playwright。旧整理组件的浏览器用例已在 179 项中执行通过。隔离配置的清理程序在最终这轮报告有 2 个临时文件留存。另有一处原生套件夹具残留在 `C:/Users/11573/Documents/IndexDesk-native-p2-layout/isolated`。系统拒绝移动该目录，自动审批策略拦截了后续的递归清理命令；审图目录单独存放五张 PNG。

四个脚本使用本机 Edge 158.0.4370.45 和现有 Python 环境。虚拟树新用例走桌面窗口注册的 13 个后端方法，并验证所有方法的调用覆盖。与基点比较，13 个公开方法的参数及默认值相同。项目项新增布尔值 `manualAssignment` 供界面显示手动归属。

- `virtual-headless.py` 覆盖冷启动、四视角、项目与条目分页、组合筛选、子类、隐藏与恢复、项目及条目编辑、规则读写、发布刷新期间浏览、翻页重置、过期回复和跨页跳转。四种桌面动作各验证一个成功回执和一个系统故障回执。打开文件、打开目录、定位和复制路径都经过后端，再在系统启动与剪贴板调用处拦截。
- `overview-headless.py` 验证首页、索引来源及设置的异步流程，包含连续 12 次刷新回执和 5 次预期失败提示。原入口等待断言迁移到了虚拟条目查询完成后的状态。
- `native-headless.py --fixture` 保留从空库建索引、应用和项目、目录及设置回归。整理部分核对已发布的位置分布和原路径。文件、目录及剪贴板动作在系统边界拦截。
- `organizer-headless.py` 将已退役的收件箱组件单独挂入隔离测试页，保留选中项、预览冲突、回收确认、撤销和恢复等回归断言。其事务只处理运行时生成的一次性文件。正式整理页只调用虚拟索引。

首次回归发现旧定位断言未计入 `CREATE_NO_WINDOW`，新分页标记与旧文件页的修改时间控件重名，旧组件的首页回调受导航锁影响。修复后重跑。原生索引夹具首次放在 AppData 临时目录下触发了既有目录排除条件，改用 Documents 下的新隔离目录。

## 版面与截图

在 1120×700 和 960×600 采集 87 个视口、滚动位置与交互状态，共 7,341 个文字及图标样本。比较节点实际前景与隐藏字形后相同位置的 Edge 背景像素，并计入透明度。最低实测对比度为 **4.6075:1**，出现在项目页签；全盘工作区及规则设置的样本均高于 6:1。覆盖焦点、悬停、禁用、选中、编辑及删除对话框、故障提示与刷新进行中。文档横向溢出、布局重叠、受检控件遮挡或裁切共 0 项。左右滚区分别滚至末项，另一栏保留原滚动位置。

素材是测试生成的两个目录树。C 侧保留真实绝对路径，D 侧目录枚举映射到另一棵真实目录树；分类、项目推断、分页和编辑来自实际 SQLite 快照。首张图含 82 个文件、6 个业务文件夹、37 个项目，所选项目有 9 个跨目录成员。源文件的路径、内容和修改时间在交互前后逐项一致。验证范围为受控进程与夹具；第二实体卷、桌面关联程序的实际启动、原生 WebView2 窗口及全系统文件事件未纳入此轮。

下列 PNG 均由 Edge 在 1120×700、设备比例 1 下直接截取，已核对尺寸和画面内容。目录为 `C:/Users/11573/Documents/IndexDesk-review/virtual-all-drive-20261204/`。

| 文件 | 画面 | SHA-256 |
| --- | --- | --- |
| 01-projects-tree.png | 同一项目内的跨盘文件与业务文件夹 | `dcc76e7fa9a420e3bdcaf77bfbce69d56c13cfa538f5b87cba34a3c3f8de2066` |
| 02-types-tree.png | 七个大类，展开文档表格 | `2030a432f71a27b3dffdccece8d9f31860d5773462621a1be1810571d6c03e5c` |
| 03-locations-view.png | C 盘常用位置与 D 盘自定义目录 | `7ee45313fe73b94f49d1274803957276b23027555a71cb945c7d45459456290b` |
| 04-residue-and-edit.png | 选择项目并归入条目的对话框 | `7b402cf7b0c512c44dca5caf0bd6e527fb3bcbb19702468a514feb5827faa0b0` |
| 05-settings-rules.png | 包含与排除路径编辑区 | `63a8dc5d1ce56bb738665a2c460b41f6521da67c95b5072f858778522c4ca52a` |

待协调者将上述五图交丰川祥子目视审查，通过后再交若叶睦。

## 复现

本次从指定工作树的后台 PowerShell 运行下列命令。Python 子进程使用 `CREATE_NO_WINDOW`，浏览器使用 `--headless=new --disable-gpu`。原生套件要求一个全新的输出目录。

```powershell
$env:PATH = "C:/Users/11573/orca/projects/indexdesk/.venv/Scripts;" + $env:PATH
$env:PYTHONPATH = "C:/Users/11573/IndexDesk-review-50f7141d-25965c42/deps"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONIOENCODING = "utf-8"
$nativeOut = Join-Path "$env:USERPROFILE/Documents" ("IndexDesk-native-" + [guid]::NewGuid())
python -B -X utf8 tests/run_virtual_unittest.py
python -B -X utf8 tests/virtual-headless.py C:/Users/11573/Documents/IndexDesk-review/virtual-all-drive-20261204
python -B -X utf8 tests/overview-headless.py $env:TEMP/IndexDesk-overview-P2-layout
python -B -X utf8 tests/native-headless.py $nativeOut --fixture
python -B -X utf8 tests/organizer-headless.py $env:TEMP/IndexDesk-legacy-p2-layout
```
