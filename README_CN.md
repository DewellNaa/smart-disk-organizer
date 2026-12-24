# Smart Disk Organizer (`sdo`) v2.3.2

<div align="center">

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg?logo=windows)](https://www.microsoft.com)
[![Python](https://img.shields.io/badge/Python-3.8%2B%20(零依赖)-3776AB.svg?logo=python)](https://www.python.org)
[![Safety](https://img.shields.io/badge/Safety-回收站守卫%20%2B%20NTFS%20Junction%20%2B%20一键回滚-brightgreen.svg)](#核心安全铁律)

**面向开发者与 AI 重度用户的 Windows 一体化磁盘清理、架构优化与 PARA 目录整理工具。**  
*纯 Python 标准库零依赖 · NTFS Junction 原位保活 · 强制原生回收站 · 事务账本一键回滚 · Agent-Native*

[English](README.md) · **简体中文** · [llms.txt](llms.txt) · [SKILL.md](SKILL.md)

</div>

---

## v2.0 带来了什么？

在 v1.0（PARA 目录整理 + Junction 保活 + 账本回滚）的基础上，v2.0 全面融合了系统级磁盘架构优化能力，并吸收了全网高星开源工具（Mole、Czkawka、kondo/npkill、CompactGUI、organize）的精华设计：

1. **系统盘架构全景诊断 (`diagnose --full`)**：可视化展示各盘符占用条、`hiberfil.sys` / `pagefile.sys`、CompactOS 状态、`WinSxS` 体积、WSL2/Docker `.vhdx`、以及 Chrome 隐藏的 ~4 GB 端侧 AI 模型（`OptGuideOnDeviceModel`）检测与组策略治理提示。
2. **现代开发 & AI 栈缓存自愈 (`clean`)**：安全清理 `uv` / `pip` / `npm` / `yarn` / `bun` / `Temp` / Electron `*-updater` 残留，支持淘汰 Playwright 与 EdgeCore 历史旧版本；内置 **`uv`/`uvx` 活跃进程锁检测降级策略**（防止 MCP Server 驻留时卡死）。
3. **沉睡项目构建产物清剿 (`purge`)**：对标 `kondo` / `npkill`，自动扫描工作区中超过 N 天未修改的 `node_modules`、`.venv`、`target`、`.next`、`dist`、`__pycache__`，一键送入回收站，轻松释放数十 GB。
4. **规则外置 + 零破坏 PARA 目录整理 (`analyze` / `organize` / `rollback`)**：支持外部 `taxonomy.json`（或 YAML）自定义规则，自动跳过 `.crdownload`/`.part` 下载中文件、冲突自动重命名防覆盖、保留原位 NTFS Junction 联接，并生成 JSON 事务账本随时一键回滚。
5. **AppData 无感跨盘外迁 (`relocate`)**：扫描膨胀的 `AppData` 目录并一键无感迁至从盘，内置 `.vhdx`/`.vmdk` 虚拟盘与嵌套 `.pnpm` 目录联接安全硬拦截。
6. **NTFS 透明无损压缩 (`compress`)**：对标 `CompactGUI`，支持开关系统 `CompactOS` 及目录级 `LZX` / `XPRESS16K` 无损压缩，自动分析并识别已压缩媒体/压缩包比例。
7. **三段式零误杀重复文件雷达 (`dedupe`) & 安装包猎手 (`installers`)**：按“文件大小 → 首尾 4KB 局部哈希 → 全量 BLAKE2b”极速查重；一键清扫遗留 `.exe`/`.msi`/`.iso` 安装包。
8. **Agent-Native 原生适配**：全命令支持 `--json` 结构化输出、白名单管理 (`whitelist`)、统一审计历史 (`history`)，仓库自带 `llms.txt` 与 `SKILL.md`。

---

## 快速安装与上手

```bash
git clone https://github.com/DewellNaa/smart-disk-organizer.git
cd smart-disk-organizer
pip install -e .
```

常用指令（**所有变更类指令默认仅预览 Dry-Run，加 `--execute` 才真正执行**）：

```bash
# 无参数启动交互式菜单
sdo

# 全盘深度诊断
sdo diagnose --full

# 预览并清理开发缓存 + 旧版 Playwright / Edge
sdo clean --playwright --edge
sdo clean --playwright --edge --execute

# 清剿 30 天未动的项目 node_modules / .venv / target
sdo purge D:\Workspaces --days 30 --min-size-mb 20
sdo purge D:\Workspaces --days 30 --min-size-mb 20 --execute

# 使用自定义规则整理 D 盘，并随时可回滚
sdo analyze D: --config taxonomy.example.json
sdo organize D: --config taxonomy.example.json --execute
sdo rollback ~/.smart-disk-organizer/ledgers/organize_ledger_YYYYMMDD_HHMMSS.json

# AppData 大目录扫描与无感外迁
sdo relocate --min-size-mb 300
sdo relocate "C:\Users\你的用户名\AppData\Roaming\LargeApp" --execute

# 目录级 NTFS LZX 无损压缩评估与执行
sdo compress D:\OldArchive --algo lzx
sdo compress D:\OldArchive --algo lzx --execute

# 多线程极速扫描 + 离线交互式 HTML5 矩形树图（对标 WizTree，点击色块下钻 + 一键复制治理命令）
sdo treemap D:\Workspaces --open

# 遗留安装包猎手 / 全盘大文件雷达 / 重复文件查重
sdo installers --min-size-mb 10
sdo radar --drives C,D --min-size-mb 500
sdo dedupe D:\Downloads --min-size-mb 10

# 只读相似图片/视频感知查重（Czkawka 驱动，严禁自动删，输出离线并排 HTML 预览页）
sdo similar D:\Downloads --open
sdo similar D:\Videos --kind video --tolerance 10 --open

# WSL2 / Docker VHDX 虚拟盘发现与瘦身（默认仅预览，加 --execute 需管理员权限）
sdo compact-vhdx
sdo compact-vhdx "C:\Users\你的用户名\AppData\Local\Docker\wsl\disk\docker_data.vhdx" --execute

# 可选本地 AI（Ollama / OpenAI 兼容接口）仅凭元数据兜底分类未命中目录
sdo analyze D: --ai --ai-model gemma3:4b

# 白名单保护与操作历史审计
sdo whitelist add D:\ImportantVault
sdo history
```

---

## 核心安全铁律

- **默认 Dry-Run**：不加 `--execute` 绝不改动磁盘文件。
- **强制原生回收站**：删除动作一律调用 Win32 `SHFileOperationW` 送入系统回收站，绝不使用不可逆硬删除。
- **物理空间对账 + 事务账本**：每次执行自动对比清理前后物理空闲空间并写入 `~/.smart-disk-organizer/history.jsonl`。

## 桌面可视化版（`v2.3.2`）

支持零依赖深空暗黑交互式旭日星图桌面界面（命令 `sdo gui`，或直接从 [GitHub Releases](https://github.com/DewellNaa/smart-disk-organizer/releases) 下载免安装绿色版双击即用）：

- **`SmartDiskOrganizer-v2.3.2-win64.zip`**（约 9 MB）：轻量版。自动探测本机已安装的 Everything / Czkawka，没有则用内置扫描器。
- **`SmartDiskOrganizer-v2.3.2-turbo-win64.zip`**（约 27 MB）：Turbo 版。内置 **Czkawka CLI（Rust, MIT）**，开箱即享多线程急速查重；若本机已安装并运行 Everything，会自动接入 MFT 极速大文件检索，未安装时自动回落至内置多线程 `os.scandir`。

用 `sdo engines` 查看当前实际启用的引擎。两者功能完全相同，差别只在扫描速度。

![Smart Disk Organizer 桌面星图界面](assets/preview-sunburst.png)

## 代码签名与隐私声明

发布流水线已接入 [SignPath.io](https://signpath.io/) 的免费开源代码签名（证书由 [SignPath Foundation](https://signpath.org/) 签发），但**只有在仓库所有者配置了 SignPath 密钥/变量后才会真正签名**。在此之前发布的二进制文件均为**未签名**状态——请在信任前检查数字签名，首次运行可能触发 SmartScreen 警告。当前状态、构建溯源与签名范围详见 [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md)；零遥测隐私承诺详见 [PRIVACY.md](PRIVACY.md)。

## 开源协议

MIT License，详见 [LICENSE](LICENSE)。
