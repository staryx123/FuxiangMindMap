# 浮想 · 气泡思维导图

Windows 桌面思维导图。主屏幕用于整理气泡与分支，“画图思想”页可按卡片收集图片、链接和多行笔记。支持玻璃与黑白两种风格。

## 安装与启动

1. 从 [最新正式版](https://github.com/staryx123/FuxiangMindMap/releases/latest) 下载文件名以 `-Windows-x64.zip` 结尾的压缩包。Windows 64 位电脑无需另装 Python。
2. 完整解压到独立文件夹，保留 `_internal` 目录。双击 `FuxiangMindMap.exe` 启动，可为它创建桌面快捷方式。
3. 已使用旧版的用户请先退出旧程序，再打开 EXE。同一 Windows 用户下会继续使用原存档。如需使用原有壁纸，将“图库”文件夹放在 EXE 旁。

## 操作

- 在主屏幕输入文字并按 Enter 创建气泡。选中气泡后输入可创建分支。
- 在右栏搜索当前页的气泡或图文框正文。输入时画布保持原位，列表只显示含关键词的条目。点击条目可定位，清空搜索恢复全部条目。
- 左上角的加号新建画图页。双击标签改名，右键删除页面。拖动“框大小”滑杆可同步调整当前页所有框。
- 将图片拖到框上，或选中框后按 Ctrl+V，也可右键粘贴图片。继续添加会保留已有图片。
- 画图页底部输入框按 Enter 保存并清空，按 Shift+Enter 换行。双击卡片文字可直接修改。
- “添加链接 +”可录入网页地址。有效地址有黑色下划线，格式有误的地址显示红字。点圆圈减号移除链接。
- 删除图文框或画图页需要确认。当前窗口内可按 Ctrl+Z 依次找回最近 50 次删除的框、画图页或主屏气泡。在文字输入区内，Ctrl+Z 优先撤销输入。

## 存档与自动更新

程序自动保存，也可以按 Ctrl+S。导图、备份与导入图片仅保存在本机的 `%LOCALAPPDATA%\FuxiangMindMap`。如需换电脑搬资料，先退出程序，备份该目录并复制到目标电脑，注意保留目标机原有存档。可选的壁纸放在启动器旁的“图库”文件夹中。

启动时及运行期间每隔 6 小时，程序会从本项目的 GitHub Releases 检查正式版，无需登录。新版本下载后会验证 SHA-256、大小、版本、来源和文件清单，单独保存到 `%LOCALAPPDATA%\FuxiangMindMapUpdates`。标题栏提示更新就绪后，正常关闭并重新打开原来的启动器即可。网络异常时可照常使用当前版本。更新包不包含个人资料，软件升级也不会同步不同电脑上的笔记。

较小的 `FuxiangMindMap-版本号.zip` 供应用自动下载，保留了 v1.1.0 启动器需要的文件名。自动更新会升级程序逻辑和界面，原有启动器保持不变。首次改用 EXE 或将来需要升级内置 Python、Qt 时，请下载完整 Windows 包。

从 v1.2.1 起，GitHub 接口返回 403 或 429 时，程序会读取同一仓库最新正式版的 `FuxiangMindMap-update.json`，继续按相同规则校验更新包。如果旧版一直没有收到更新，也可手动下载完整 Windows 包，解压到新文件夹后运行。

## 开发、验证与发布

使用 Windows x64 和 Python 3.11，在项目根目录运行以下命令。源码调试入口为 `python app.py`。测试使用临时存档。

```powershell
python -m pip install -r requirements.txt pyinstaller==6.21.0 pyinstaller-hooks-contrib==2026.6
python -m unittest discover -s tests -v
python tools/verify_mindmap.py
python tools/build_release.py --repository staryx123/FuxiangMindMap
python tools/build_exe.py
```

两个压缩包均输出到 `artifacts/releases`。EXE 构建目录为 `artifacts/windows/FuxiangMindMap`，请在独立目录解压使用。为保护已有文件，构建器遇到同版本 Windows 压缩包或被修改的构建目录会停止。

维护者将 `VERSION` 改为新的三段数字版本号，例如 `1.2.2`，在有推送权限的 Git 环境中运行 `./tools/publish_release.ps1 -Tag v1.2.2`。脚本核对文件清单、运行测试、试打更新包并将源码提交到 main。main 的 VERSION 改变时，Release 工作流在 Windows 上测试并发布两个压缩包和更新清单，支持在 Actions 中手动重试。
