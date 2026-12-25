# 请 Codex 安装赛博打工崽

给正在**目标电脑上**运行的 Codex 发这句话就可以。

> 请从 https://github.com/Dalalala-art/saibo-dagongzai 安装赛博打工崽。读取主分支 install/README.md，自动判断本机系统和芯片，核验对应的官方安装包并安装。保留我的工程和已有版本。告诉我安装位置、版本和首次启动结果。

## 给 Codex 的操作说明

在用户授权的电脑上读取本仓库 `main` 分支的安装脚本并检查内容。已有可信工作副本时用本地文件。没有副本时，可从下表对应的 GitHub 链接读取单个脚本，先保存并核查内容，再从本地执行。不要把网络响应直接交给命令解释器。以下示例以仓库根目录为当前目录。

1. 先确认本次终端所在电脑。Mac 终端的 `uname -s` 为 `Darwin`。Windows 本机使用 Windows PowerShell。遇到 WSL、容器、远程开发机或没有本机权限时，先定位真正的安装目标，不能按代理环境猜包。
2. 选择该系统唯一的脚本。脚本自行识别芯片。平台检查不联网，版本查询只读取 GitHub 元数据。用户只询问版本时，运行到查询为止。
3. 用户已要求安装时，执行对应安装命令。无需让用户选择版本号、芯片或文件。遵守系统的权限与安全提示，安装过程中保留运行中的工程，遇到同名旧版先停下。不要关闭系统防护、移除下载隔离标记、跳过脚本执行策略或强制退出工作台。
4. 回读实际安装位置和版本。说明是否已打开应用、看到工作台首页，或还需要用户完成系统确认和账号登录。未经核实不要宣称启动成功。语音模型等大文件按应用内提示另行确认。

| 本机系统 | 只查平台 | 只查适用版本和下载地址 | 确认安装时运行 |
|---|---|---|---|
| [macOS](https://github.com/Dalalala-art/saibo-dagongzai/blob/main/install/macos.sh) | `/bin/bash install/macos.sh --platform` | `/bin/bash install/macos.sh --resolve` | `/bin/bash install/macos.sh` |
| [Windows](https://github.com/Dalalala-art/saibo-dagongzai/blob/main/install/windows.ps1) | `powershell.exe -NoProfile -File install/windows.ps1 -PlatformOnly` | `powershell.exe -NoProfile -File install/windows.ps1 -ResolveOnly` | `powershell.exe -NoProfile -File install/windows.ps1` |

## 匹配和保护规则

- macOS 15 及以上版本选择原生架构。Apple 芯片即使通过 Rosetta 运行，也选择 `macOS-arm64.dmg`。Intel 选择 `macOS-x86_64.dmg`。脚本优先复制到 `/Applications`，不可写时使用 `~/Applications`，不要求管理员权限。
- Windows 10 从 1809 开始支持 x64，Windows 11 x64 使用相同的 `Windows-x64-Setup.exe`。Windows 11 ARM64 选择同一个 x64 兼容包并提示模拟运行，这一路径未经 ARM64 真机验证。Windows 10 ARM64、32 位 Windows 和其他未支持系统停止安装。Windows 保留向导交互，由用户在窗口确认。
- 脚本按系统和芯片分别查找本仓库版本号最高的正式版。Mac 和 Windows 可以分开发行，例如 Mac 使用 v1.2.0，Windows 仍可选 v1.1.0。草稿和预发行版不参与。网络失败、没有匹配项或匹配包校验不完整时停止，不能猜下载地址或改用另一架构。
- 只接受官方仓库内与标签、平台和文件名完全一致的发布资源。安装前核对 GitHub 公布的两个 SHA-256 摘要、校验文件中的包名和校验值，以及下载文件的实际摘要。摘要用于检测下载损坏或文件不匹配，无法独立证明发布者身份。
- Mac 在只读挂载后和复制后核对应用标识、版本、可执行文件架构和代码签名。当前 Mac 包为本地签名，未作 Apple 开发者签名与公证。Windows 包未作商业代码签名。若系统阻止打开，保留拦截状态并报告具体提示。
- 已有工作台时，先确认应用、运行状态和历史工程位置。脚本不会自动覆盖默认位置的同名应用。Windows 使用自定义路径时，请避免在向导中选取已有程序目录。

## 离线测试

以下命令使用模拟发行列表和临时校验文件，不下载或安装软件。分别在对应系统运行。

```sh
/bin/bash install/test-macos.sh
```

```powershell
powershell.exe -NoProfile -File install/test-windows.ps1
```

## 已经安装过

从 v1.3.0 起，打开工作台，在顶栏点「检查更新」，确认后点「更新并重启」。更早版本请先阅读[首次升级说明](../README.md#工作台更新)。安装脚本继续保护已安装的同名应用。
