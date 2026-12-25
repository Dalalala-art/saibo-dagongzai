# 赛博打工崽

面向医生口播与医学科普的 Windows 和 macOS 视频工作台。导入一条原片，分别制作和审阅成片、封面、发布标题与标签。只有主题或脚本时，也可以单独制作科普视频。

**中文界面 · 本机运行 · [全部版本](https://github.com/Dalalala-art/saibo-dagongzai/releases) · [素材配置](素材接入.md) · [第三方许可](THIRD_PARTY.md)**

## 让 Codex 自动安装

在要使用工作台的电脑上，复制下面这句话发给 Codex。

> 请帮我安装 https://github.com/Dalalala-art/saibo-dagongzai ，按仓库的 AGENTS.md 自动识别系统和芯片，校验安装包后再安装。

[安装脚本](install/README.md)会匹配本机最新的正式安装包，检查下载地址与 SHA-256。Mac 使用 Rosetta 时也会识别实际芯片。已有同名应用时保留原版。系统安全提示、账号登录和大文件下载由使用者确认。

### 手动下载

| 系统 | 安装包 | 校验 |
| --- | --- | --- |
| Mac · Apple 芯片 | [下载 DMG v1.3.0](https://github.com/Dalalala-art/saibo-dagongzai/releases/download/v1.3.0/SaiboStudio-1.3.0-macOS-arm64.dmg) | [SHA-256](https://github.com/Dalalala-art/saibo-dagongzai/releases/download/v1.3.0/SaiboStudio-1.3.0-macOS-arm64.dmg.sha256) |
| Mac · Intel | [下载 DMG v1.3.0](https://github.com/Dalalala-art/saibo-dagongzai/releases/download/v1.3.0/SaiboStudio-1.3.0-macOS-x86_64.dmg) | [SHA-256](https://github.com/Dalalala-art/saibo-dagongzai/releases/download/v1.3.0/SaiboStudio-1.3.0-macOS-x86_64.dmg.sha256) |
| Windows 10 / 11 · x64 | [下载 EXE v1.3.0](https://github.com/Dalalala-art/saibo-dagongzai/releases/download/v1.3.0/SaiboStudio-1.3.0-Windows-x64-Setup.exe) | [SHA-256](https://github.com/Dalalala-art/saibo-dagongzai/releases/download/v1.3.0/SaiboStudio-1.3.0-Windows-x64-Setup.exe.sha256) |

![工作台的剪辑包装和选材界面](docs/workbench.png)

## 工作台更新

从 v1.3.0 起，Mac 和 Windows 安装版都可在顶栏点 **检查更新**。看到版本、大小和说明后，点 **更新并重启**。只在你操作时查询 GitHub 正式版，下载过程可以取消。使用最新版时会直接提示结果。启动工作台不会自动检查更新。

**旧版只需手动升级一次。** 已安装 Mac v1.2.0 或 Windows v1.1.0 时，先等任务完成，保存输入，退出工作台。Mac 用户打开上方对应 DMG，在原安装位置替换同名应用。Windows 用户直接运行新版 Setup.exe 并沿用已有安装目录。保留数据目录，无需先卸载。自动安装脚本遇到同名应用会停下以避免误覆盖。

- 更新仅更换程序。已保存的任务、配置、媒体、语音模型、审片记录和导出保留在用户目录。尚未提交的表单不会跨重启恢复。更新前可以用「打开数据目录」备份，外部原始素材另行保留。
- 工作台在开始下载和安装前都会检查正在制作、上传、配置、保存的任务。如果提示忙碌，等完成再试。断网、取消下载或校验失败会保留当前程序。请勿在更换程序时强制关机或重复安装。
- Mac 须从有写权限的 /Applications 或 ~/Applications 下的「赛博打工崽.app」启动。系统明确拒绝打开且没有实例运行时，更新助手会尝试换回旧版。启动结果不明时保留现场，更新日志在用户目录 updates 下的 mac-update.log。Windows 根据当前用户的安装记录更新，失败时查阅数据目录下的 launcher.log。若需恢复，可退出工作台后用对应版本的安装包修复，先保留用户目录副本。
- 开发者从源码运行的工作台不启用安装版更新。后续发布见[发布与维护](docs/releasing.md)。

## Mac 安装版

适用于 macOS 15 及以上。打开 DMG，将「赛博打工崽」拖入「应用程序」，推出镜像后打开工作台。仅使用 ad hoc 本地签名，未经 Apple Developer ID 签名和公证，首次打开可能被 macOS 拦截。请核对来源并保留系统安全检查。

1. 工作台自带原生窗口、Vision 取景器、Metal 辅助程序、Python、转写引擎、Node.js、Playwright、无头 Chromium 和 Codex CLI。无需另行搭建开发环境。
2. 在「首次使用」里登录自己的 Codex 账号。与 Windows 安装版一样，默认使用登录账号可用的默认模型和 high 推理档，智能制作可能联网并消耗账号额度。
3. 若缺少可用的视频工具，按提示下载 FFmpeg 和 ffprobe（约 47–54 MB）。医生口播转写需 Whisper large-v3（约 3.1 GB），优先复用已有模型。三维医学图谱需要单独安装 Blender 5.2+。建议为应用、组件及缓存预留至少 10 GB，原片和导出另计。
4. 用「打开数据目录」查看 `~/Library/Application Support/SaiboStudio/` 中的 jobs、exports 和 media。个人素材放在 media 下，应用更新时保留数据目录。不要把项目写入应用包。遇到 4899 端口冲突时先保存任务并退出另一份工作台。

[Mac 构建与测试](.github/workflows/macos.yml) · [发行说明](docs/v1.3.0.md)

## Windows 安装版

适用于 Windows 10 1809 及以上、Windows 11 的 x64 电脑。请下载发行页的 **Setup.exe**，源码压缩包仅用于开发。当前版本尚未做商业代码签名。请核实下载来源，可用 PowerShell 的 Get-FileHash 与同版本的 SHA-256 对照。遇到系统拦截时请先核实来源，不要关闭防护。

1. 双击安装，保留默认安装目录，使用桌面快捷方式。窗口启动后浏览器自动打开工作台。关闭网页不会结束后台，退出请使用启动器。
2. 在「首次使用」里登录自己的 Codex，点击下载 FFmpeg 视频组件（约 264 MB）。需要处理医生口播时再下载 Whisper large-v3（约 3.1 GB）。建议为安装、模型和工作缓存预留至少 10 GB 及足够的原片和导出空间。下载由使用者确认，需能访问 GitHub 和 Hugging Face。
3. 已随包提供 Python、转写引擎、OpenCV、Node.js、Playwright、无头 Chromium 和 Codex CLI。三维图谱单独需要 Blender 5.2+。Windows 使用本地 OpenCV 估计面部和动作，侧脸、画面遮挡与原字幕须复核。Mac 保留 Vision 取景。
4. Windows 默认使用登录账号的 Codex 默认模型与 high 推理档。任务消耗取决于该账号。支持下方模型变量。若需要初始化 Windows 沙箱，使用「打开 Codex」按官方提示完成。不使用共享密钥。
5. 点击「打开数据目录」可找到项目、导出和本地媒体文件夹，位置为 %LOCALAPPDATA%\SaiboStudio 下的 jobs、exports、media。卸载保留这些目录。曲库和音效按[素材说明](素材接入.md)放到 media 下。不要把个人文件存进程序安装目录。

[安装使用说明](windows/Windows使用说明.txt) · [Windows 构建与测试](.github/workflows/windows.yml) · [Codex Windows 环境说明](https://developers.openai.com/codex/windows/)

## 从一段原片开始

1. 先用一段有权处理、已脱敏的短片。选择「需要精细化粗剪」或「已经粗剪，只做包装」。后者保留原始顺序、切点、语速、配乐和片尾。
2. 从字幕下嵌入、硬切素材、医生小窗、混合风格中选一种。混合精剪会比较原序、局部调整和整段重排，保留原句和对应时码。建议先看[结构取舍](赛博打工崽/workbench/guides/结构取舍.md)。
3. 医生入口可选网络素材或五种画风。文字入口使用五种画风。可在备注中说明已有字幕、片头素材、要保留的段落或音乐要求。
4. 审阅字幕、构图、切点、音轨和来源，分别返修视频、封面或发布文字。保存到本地发布包，发布前由使用者核实医学内容、肖像和素材授权。

## macOS 源码运行条件

下文仅适用于开发者从源码运行。界面和视频工具在本机运行，智能制作由本机已登录的 Codex CLI 调用模型，可能联网并消耗账户额度。不要提交未经授权的敏感资料。工作台不自带账户、服务额度、模型权重、客户项目、私人样片或音频库。

| 部件 | 用途 |
| --- | --- |
| macOS 13+ 和 Xcode Command Line Tools | 编译原生窗口、Vision 取景器，使用系统渲染沙箱 |
| Python 3.11+、NumPy、Pillow 9.1+ | 后台、画面与封面处理 |
| faster-whisper 和已有本地模型目录 | 医生原片中文转写，目录需含 model.bin、config.json、tokenizer.json |
| Node.js、Playwright 与匹配的 Chromium | 字幕和图层合成 |
| FFmpeg、ffprobe | 需含 libx264、libx265、zscale |
| 已登录且支持 app-server 的 Codex CLI | 任务制作、素材调度与返修，模型和推理档取决于使用者账户 |
| Blender 5.2+ | 可选，三维医学图谱工作流使用 |

在仓库根目录运行。已装好依赖时可跳过环境准备步骤。脚本不会自动下载软件，也不会替你登录。

<details>
<summary>在独立目录中准备 Python 和 Node 依赖</summary>

下列命令会下载依赖，只在你决定安装时执行。系统工具、FFmpeg、Codex CLI 和本地语音模型需自行准备。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm install --no-save --no-package-lock playwright
./node_modules/.bin/playwright install chromium
export MEDICAL_ASR_PYTHON="$PWD/.venv/bin/python"
export MEDICAL_ASR_MODEL="/path/to/local-whisper-model"
```

</details>

```sh
./start.sh --build
./start.sh --check
./start.sh
```

在浏览器打开 [127.0.0.1:4899](http://127.0.0.1:4899)。用 Ctrl+C 停止终端服务。也可在构建后直接打开 `赛博打工崽/workbench/赛博打工崽.app`，保留原目录结构。Finder 可能不继承终端中的环境变量，使用自定义配置时优先用终端。若解压工具未保留执行位，可用 `sh start.sh` 运行同样的命令。

## 自定义环境与模型

| 变量 | 作用 |
| --- | --- |
| `CYBERSTUDIO_PYTHON` | 后台 Python，默认优先仓库内 .venv |
| `MEDICAL_ASR_PYTHON`、`MEDICAL_ASR_MODEL` | 已有转写环境的 Python 和模型目录 |
| `CYBERSTUDIO_NODE_MODULES`、`PLAYWRIGHT_BROWSERS_PATH` | 已有 Node 依赖和浏览器位置 |
| `CYBERSTUDIO_MODEL` | 自定义默认模型，覆盖视频、封面和标题。填本机账号可用的模型 ID |
| `CYBERSTUDIO_EFFORT`、`CYBERSTUDIO_ASSET_EFFORT` | 默认推理档和五种画风新做素材时的档位。只设置前者时两阶段沿用同一档 |

macOS 未覆盖配置时，视频沿用 `gpt-6.3-astra` / `ultra`，五种画风新做素材用 `persistent`，封面与标题用 `gpt-6.2-sol` / `high`。如果账号不支持，请用上面的变量指定可用组合后再启动。`--check` 只检查本地依赖，不产生模型请求。

## 数据与权限

- macOS 默认数据和导出目录分别为 `赛博打工崽/任务数据` 和 `赛博打工崽/发布包`。建议单独存放，例如 `./start.sh --serve --data "$HOME/Studio/jobs" --export "$HOME/Studio/exports"`。升级前先将任务、原片、授权素材和配置另行备份。保留任务引用的原片路径。
- 服务只监听回环地址。请在可信电脑运行，不要转发本地端口。制作时 CLI 可能接收脚本、字幕和任务上下文。核对本机已启用的工具与账户数据规则。
- 收到命令、文件变更或权限审批时，先核对具体范围。只有输入「同意本次」才允许，其他回答按拒绝处理。扩展权限限本轮。不要分享任务数据、审批内容和含私人路径的日志。
- 仅接入有权使用的音效与音乐。空库保留原声。自有样片可选，未配置时按文字指南试做。来源待核的素材仅限本地审片。

## 检查与版本

用运行工作台的 Python 执行 `python3 -B tests/smoke.py`，检验脚本入口、结构保护、显式审批和内置模型数据。测试不调用远程模型。新版本见 [Releases](https://github.com/Dalalala-art/saibo-dagongzai/releases)，每个版本保留独立标签。更新前可在空目录验证新版，再迁移自己的配置。

自有代码采用 [MIT](LICENSE)。第三方字体与解剖数据按[各自许可](THIRD_PARTY.md)使用。
