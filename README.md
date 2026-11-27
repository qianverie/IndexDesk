# IndexDesk

IndexDesk 是基于 Everything 的 Windows 桌面文件库。它在本机索引上提供文件搜索、缩略图、快捷方式分类和六套可切换的浏览视图。

## 开始使用

1. 安装 Python 3.12、Microsoft Edge WebView2 Runtime 和 Everything，并启动 Everything。
2. 从 [voidtools 官方下载页](https://www.voidtools.com/downloads/) 获取 Everything 命令行工具 `es.exe`，放入 `%LOCALAPPDATA%\EverythingFileCatalog` 或 PATH。
3. 在仓库目录安装 Python 依赖，然后双击 `启动.cmd`。

```powershell
py -3.12 -m pip install -r requirements.txt
```

也可从命令行指定 ES 工具的位置。

```powershell
py -3.12 main.py --es "C:\Tools\es.exe"
```

`Ctrl+1` 至 `Ctrl+5` 依次切换到搜索即界面、时间河流、空间版图、便当仪表盘和键盘流分栏。使用 `Ctrl+Shift+T` 可循环切换，包括经典网格。文件库和主题偏好保存在本机。

[使用说明](使用说明.md) · [架构及接口说明](改版说明.md)
