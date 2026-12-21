# 浮想 · 气泡思维导图

Windows 桌面思维导图。主屏幕用于整理气泡与分支，“画图思想”页可按卡片收集图片、链接和多行笔记。支持玻璃与黑白两种风格。

## 安装与启动

1. 安装 64 位 Python 3.11。
2. 从 [最新正式版](https://github.com/staryx123/FuxiangMindMap/releases/latest) 下载名称以 `FuxiangMindMap-` 开头的版本压缩包，解压到独立文件夹。
3. 在解压目录打开终端，执行 `python -m pip install -r requirements.txt` 安装 PySide6。
4. 双击 `app.pyw`。也可以在该目录执行 `python app.pyw`。

## 操作

- 在主屏幕输入文字并按 Enter 创建气泡。选中气泡后输入可创建分支。右侧可以搜索和定位。
- 左上角的加号新建画图页。双击标签改名，右键删除页面。拖动“框大小”滑杆可同步调整当前页所有框。
- 将图片拖到框上，或选中框后按 Ctrl+V，也可右键粘贴图片。继续添加会保留已有图片。
- 底部输入框按 Enter 保存并清空。点卡片右下角“换行 +”可接着已有文字写下一行，编辑中也可按 Shift+Enter。双击卡片文字可直接修改。
- “添加链接 +”可录入网页地址。有效地址有黑色下划线，格式有误的地址显示红字。点圆圈减号移除链接。
- 删除图文框或画图页需要确认。当前窗口内可按 Ctrl+Z 依次找回最近 50 次删除的框、画图页或主屏气泡。在文字输入区内，Ctrl+Z 优先撤销输入。

## 存档与自动更新

程序自动保存，也可以按 Ctrl+S。导图、备份与导入图片仅保存在本机的 `%LOCALAPPDATA%\FuxiangMindMap`。如需换电脑搬资料，先退出程序，备份该目录并复制到目标电脑，注意保留目标机原有存档。可选的壁纸放在启动器旁的“图库”文件夹中。

启动时及运行期间每隔 6 小时，程序会从本项目的 GitHub Releases 检查正式版，无需登录。新版本下载后会验证 SHA-256、大小、版本、来源和文件清单，单独保存到 `%LOCALAPPDATA%\FuxiangMindMapUpdates`。标题栏提示更新就绪后，正常关闭并重新打开原来的启动器即可。网络异常时可照常使用当前版本。更新包不包含个人资料，软件升级也不会同步不同电脑上的笔记。

## 验证与发布

在项目根目录运行以下命令。测试使用临时存档。

```powershell
python -m unittest discover -s tests -v
python tools/verify_mindmap.py
python tools/build_release.py --repository staryx123/FuxiangMindMap
```

本地生成的发行包位于 `artifacts/releases`。维护者将 `VERSION` 改为新的三段数字版本号，例如 `1.1.1`，在有推送权限的 Git 环境中运行 `./tools/publish_release.ps1 -Tag v1.1.1`。脚本会核对文件清单、运行测试、试打包并将源码提交到 main。仓库的 Release 工作流在 main 的 VERSION 改变时创建对应标签和正式版，支持在 Actions 中手动重试。仅修改本地文件或普通文档不会发布新版。
