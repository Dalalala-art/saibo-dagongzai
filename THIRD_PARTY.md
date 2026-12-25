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
