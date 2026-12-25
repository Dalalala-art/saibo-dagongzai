# 随附资源

仓库根目录的 MIT 声明覆盖本项目自有代码。以下资源保留各自的许可、版权和署名。

## Noto Sans SC

`templates/medical-tablet/visual/speech.woff` 保留字体元数据，附[版权声明](templates/medical-tablet/visual/LICENSES.md)和 [SIL Open Font License 1.1](templates/medical-tablet/visual/OFL.txt)。

## BodyParts3D

BodyParts3D, © The Database Center for Life Science.

BodyParts3D, Copyrightc 2008 Life Science Integrated Database Center licensed by CC Display-Inheritance 2.1 Japan

[数据目录](赛博打工崽/workbench/atlas-data)包含 BodyParts3D.tsv、原样保留的 STL 文件和 [LICENSE_content](赛博打工崽/workbench/atlas-data/LICENSE_content)。来源为[固定版本的镜像](https://github.com/Kevin-Mattheus-Moerman/BodyParts3D/tree/2c83c698788cff57f6317bddcf712e7acfbea7d8/assets/BodyParts3D_data/stl)，按镜像随附的 [CC BY-SA 2.1 Japan](https://creativecommons.org/licenses/by-sa/2.1/jp/) 保留署名和同许可要求。参见[原始数据说明](https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html)。索引覆盖镜像全部条目，包内仅包含部分网格。`atlas_assets.py --offline` 可限制为本地文件。

外部应用、模型服务、用户另行配置的字库、音效、背景音乐、参考片和网络素材均未随本仓库授权。

## Windows 安装版

安装包附带独立运行时。根目录 MIT 许可不替代以下组件的原有条款。安装目录的 runtime/notices、Python 的 dist-info、Node 模块和浏览器资源目录保留第三方声明与版本记录。

- [CPython 3.12.10](https://www.nuget.org/packages/python/3.12.10) 及独立的 Python 二进制包，包括 NumPy、Pillow、Pillow HEIF、OpenCV、faster-whisper、CTranslate2、PyAV 和各传递依赖。对应组件见 [Windows 构建脚本](windows/runtime.ps1) 及运行时中的 python-wheels.txt。
- [Visual C++ 运行库](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files) 的应用本地组件。
- [Node.js](https://github.com/nodejs/node)、[Playwright](https://github.com/microsoft/playwright) 和 [Chromium](https://www.chromium.org/) 用于本地渲染。
- [Codex CLI](https://github.com/openai/codex/releases/tag/rust-v0.180.0) 来自项目发布的 win32-x64 包，保留 LICENSE、NOTICE 和配套命令行组件。

下列组件不包含在安装包内。用户明确选择后，工作台才会从上游获取 [FFmpeg 9.1 完整版](https://github.com/GyanD/codexffmpeg/releases/tag/9.1) 或 [Systran faster-whisper-large-v3](https://huggingface.co/Systran/faster-whisper-large-v3)。Blender 请从其[官方下载页](https://www.blender.org/download/)单独获取。

## macOS 安装版

DMG 中的应用保留独立运行时与随附的许可文件。打开应用包后，可在 `Contents/Resources/studio/runtime` 下查看组件。版本列表见 `notices/python-wheels.txt` 和 `node/package-lock.json`。

- [CPython 3.12.16 独立构建](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) 以及 Python 包，包括 NumPy、Pillow、CTranslate2、faster-whisper、ONNX Runtime、PyAV 及各自依赖。构建来源见 [macos/runtime.sh](macos/runtime.sh)。
- [Node.js 22.22.0](https://nodejs.org/dist/v22.22.0/)、[Playwright 1.60.0](https://github.com/microsoft/playwright/releases/tag/v1.60.0) 与相应 Chromium Headless Shell 供本地画面合成。
- [Codex CLI](https://github.com/openai/codex/releases/tag/rust-v0.180.0) 使用对应 CPU 的 macOS 版本。LICENSE 和 NOTICE 见 notices 目录。

应用优先使用已有兼容工具。独立的 [FFmpeg 及 ffprobe 命令行组件](https://github.com/video-commander/ffmpeg-builder/releases/tag/v9.0.1-4) 与 [Systran faster-whisper-large-v3 模型](https://huggingface.co/Systran/faster-whisper-large-v3) 由用户选择后按需下载。Blender 单独安装。

## 画风示例与贪吃猫

五部示例视频（其中三部也用于等待播放）及缩略图来自 Dalala 的赛博打工崽项目。平板速写从原画层独立渲染，不包含医生原片与声音。游戏页面、脚本、样式及对应美术资源由 Dalala 从自己的封面工作台提供，保留原作署名和使用条件。随工作台提供的媒体和游戏素材供应用内使用，代码许可不代表授予独立转售或再许可这些资源的权利。
