# IndexDesk

IndexDesk 是 Windows 本地文件整理台。启动后可按项目、类型或位置浏览全盘只读索引，虚拟归属仅保存在本地数据库；文件库概览另提供 Everything 索引浏览。它在本机索引上提供文件搜索、缩略图、快捷方式分类和六套可切换的浏览视图。

## Windows x64 独立版

完整解压独立版 ZIP，双击 `IndexDesk.exe`。包内附带 Python 运行时，文件库默认保存在 `%LOCALAPPDATA%\EverythingFileCatalog`。首次打开会在后台索引本地目录。窗口使用 Microsoft Edge WebView2 Runtime。

## 从源码安装开发版

首页可搜索文件、项目和应用。在设置中选择要扫描的本机目录，可添加归档目录、工作目录或整个盘符。Everything 提供可选的全盘索引。

1. 安装 Python 3.12 和 Microsoft Edge WebView2 Runtime。
2. 如需使用 Everything 全盘索引，启动 Everything，解压其命令行工具，在「索引设置」中选择 `es.exe` 并保存。也可将它放入数据目录或 PATH 供自动查找。[voidtools 官方下载页](https://www.voidtools.com/downloads/)
3. 将仓库放在希望长期保留的位置，在该目录打开 PowerShell 并运行开发版安装脚本。脚本会创建项目专用的 Python 环境，安装依赖，添加当前用户的开始菜单入口。

```powershell
.\安装开发版.ps1
```

从开始菜单打开 IndexDesk。首次创建文件库需要等待索引完成。需要在 Windows 登录后使用 `Ctrl+Alt+I` 时，可显式运行 `.\安装开发版.ps1 -EnableStartupHotkeys`；仅在应用运行期间使用可指定 `--session-hotkeys`。要用单独的 Win 键打开启动台，在「索引设置」中勾选「单按 Win 呼出 IndexDesk」。同一位置可开启系统托盘提醒，关闭窗口时保留托盘图标，通过右键菜单退出。

双击 `启动.cmd` 也会使用项目的虚拟环境。命令行可指定 ES 工具的位置。

```powershell
.\.venv\Scripts\python.exe main.py --es "C:\Tools\es.exe"
```

`Ctrl+1` 至 `Ctrl+5` 依次切换到搜索即界面、时间河流、空间版图、便当仪表盘和键盘流分栏。使用 `Ctrl+Shift+T` 可循环切换，包括经典网格。文件库和主题偏好保存在本机。

[使用说明](使用说明.md) · [架构及接口说明](改版说明.md)

全盘虚拟项目树提供独立的原生扫描、虚拟归类和分页 API。运行 `python -B main.py --virtual-refresh` 可无界面刷新并输出逐盘统计。[Phase 1 前端契约](docs/virtual-api.md)

要移除本次安装创建的开始菜单与登录入口，可在原仓库目录运行 `.\安装开发版.ps1 -RemoveShortcuts`。此操作保留本机索引、固定项和项目关联。
