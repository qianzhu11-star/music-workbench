# 音乐工作台 / Music Workbench

为 Windows 定制的音乐搜索与双份保存工具。基于 [MorseWayne/musicdl-gui](https://github.com/MorseWayne/musicdl-gui)，保留原项目 MIT 许可和作者署名；音乐服务适配由独立依赖 [CharlesPikachu/musicdl](https://github.com/CharlesPikachu/musicdl) 提供，并遵守该依赖自身许可。

## 换电脑使用

1. 安装 **Python 3.13（64 位，包含 pip）**。
2. 下载本仓库 ZIP（Code → Download ZIP），解压到任意可写目录。也可以 `git clone`。
3. 首次双击 `install.bat`，等待依赖安装完成。
4. 双击 `start.bat` 启动。以后直接运行 `start.bat`。

默认无需编辑配置：程序会使用项目文件夹内的 `music` 作为正式曲库、`phone` 作为手机副本目录。不存在时会自动创建。Python 使用项目内 `.venv`，没有写死盘符、用户名或本机 Python 路径。

```text
music-workbench/
├─ install.bat       首次安装依赖
├─ start.bat         日常启动
├─ music/            正式曲库（运行时生成，不上传 GitHub）
├─ phone/            可复制到手机的独立副本（运行时生成）
└─ settings.json     本机配置（自动生成，不上传 GitHub）
```

## 功能

- 输入歌名或歌手查本地；支持显示同曲多个位置、已整理与待整理状态。
- 各在线来源独立搜索，先返回先显示；支持停止等待，时限可选 12 / 30 / 60 秒。
- 可提前勾选下载，自动停止尚未完成的搜索，保留已选结果。
- 成功下载后按“歌手-歌名”命名，同时保存手机副本和正式曲库副本。
- 副本经过 SHA-256 校验；已有相同内容的曲库文件会复用，不重复入库。重复下载仍然允许。
- 同名不同内容另存编号，不覆盖旧歌；复制失败时保留下载原文件并说明错误。

## 移动整个项目

配置保存相对于项目的路径。关闭程序后，可将整个项目目录（包含 `music`、`phone` 和自己的 `settings.json`）移动到同一台电脑的其他位置；换电脑时重新运行 `install.bat` 重建 Python 环境。不要把旧电脑的 `.venv` 当作可迁移环境复制。

GitHub 仅备份程序，不包含你的歌曲、Cookies 或本机配置。已有曲库需要自行从旧电脑复制到新电脑的 `music`，需要传手机的副本放到 `phone`。Cookies 只在确有需要时于本地设置中填写。

设置中也可更换目录；同一盘符的路径会保存为相对路径。Windows 无法用相对路径表达其他盘符，跨盘选择会保留绝对路径；要整套迁移免设置，请使用默认目录。

## 开发与验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

已验证环境：Windows、Python 3.13、musicdl 2.13.6、PyQt5 5.15.11。音乐平台接口会变化，超时或无结果时可换来源、延长时限。升级 `musicdl` 前请单独验证兼容性。

本项目不包含任何音乐资源；请遵守各平台条款和适用版权规定。
