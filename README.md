# Smart Disk Organizer (SDO)

<div align="center">

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D6.svg?logo=windows)](https://www.microsoft.com)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg?logo=python)](https://www.python.org)
[![Methodology](https://img.shields.io/badge/Taxonomy-PARA%20%2B%20Johnny.Decimal-orange.svg)](#taxonomy-architecture)
[![Safety](https://img.shields.io/badge/Safety-NTFS%20Junction%20Preserved-brightgreen.svg)](#core-innovations)

**The intelligent, developer-first Windows drive organizer.**  
*Combines PARA + Johnny.Decimal taxonomy with seamless NTFS Junction preservation and atomic rollback ledgers.*

[English](#features) | [简体中文](#-为什么需要-smart-disk-organizer)

</div>

---

## 💡 为什么需要 Smart Disk Organizer？

如果你是开发者、AI 极客或重度 Windows 用户，你的 D 盘或根目录下一定平铺着 **50 ~ 100+ 个杂乱的文件夹**（各类 Python 虚拟环境、Node 运行时、微信/飞书数据、开发项目、单机游戏与安装包混在一起）。

普通的文件整理脚本或商业软件存在**致命痛点**：
* ❌ **无脑移动**：机械地将包含 Python 环境或 Node 模块的文件夹归档，导致全局 `PATH` 断裂、IDE 报错、自动化脚本全部报废。
* ❌ **缺乏后悔药**：一旦移动了上百个文件，没有撤回记录，手工复原极其痛苦。

### 🌟 Smart Disk Organizer 的革命性创新

1. **🔗 运行时无感双层映射 (Junction Preservation)**：
   在将工作区、运行时环境（如 `node.js`、`agent-reach-venv` 等）归入标准化层级的同时，**原位自动建立底层 NTFS Junction 目录联接**。
   *所有现有的命令行脚本、IDE 路径、快捷方式继续 100% 正常运行，零破坏、零报错！*
2. **⏪ 事务性可逆账本 (Atomic Rollback Ledger)**：
   每次迁移均自动记录结构化 JSON 事务账本，支持秒级一键原路无损回滚！
3. **📐 科学的顶层架构 (PARA + Johnny.Decimal)**：
   将百余个杂乱根目录瞬间收敛为清晰的 6 大规范分类。

---

## 🏛️ 六大顶层架构设计 (Taxonomy)

```text
D:\
├── 00_System_Relocated\   <-- [底层映射] 从系统盘迁移的 AppData、浏览器用户数据
├── 01_Workspaces\         <-- [工作区] 代码工程、自动化项目 (保留原位 Junction)
├── 02_Business_Vault\     <-- [商业资产] 运营资料库、独立站资产、财务文档
├── 03_Apps_Runtime\       <-- [工具链] 绿色软件、Python/Node 运行时 (保留原位 Junction)
├── 04_Media_Entertainment\<-- [多媒体] 单机游戏、影视剧集、音视频资产
└── 05_Downloads_Inbox\    <-- [集水池] 百度网盘、阿里云、微信等各端下载汇总
```

---

## 🚀 快速上手 (Quick Start)

### 1. 扫描与智能分析 (Analyze)
仅需几秒，穿透扫描驱动器并输出智能归类方案：
```bash
python disk_organizer.py analyze --drive D:
```

### 2. 安全试运行预览 (Dry-Run)
默认处于安全预览模式，不修改任何磁盘文件：
```bash
python disk_organizer.py organize --drive D:
```

### 3. 限定单类或正式执行 (Execute)
确认无误后添加 `--execute` 参数开始无感重构：
```bash
# 示例：仅整理商业资产目录
python disk_organizer.py organize --drive D: --category 02_Business_Vault --execute

# 全量安全重构
python disk_organizer.py organize --drive D: --execute
```

### 4. 一键撤销与回滚 (Rollback)
如果对整理结果不满意，随时根据生成的账本一键复原：
```bash
python disk_organizer.py rollback --ledger "migration_ledger_20261113_065800.json"
```

---

## 🛡️ 安全基准与系统保护

* **核心资产免死保护**：`$Recycle.Bin`、`System Volume Information`、`pagefile.sys` 等底层保留文件绝对隔离，绝不触碰。
* **隔离策略**：未能 100% 置信命中的未知目录自动列入隔离清单，杜绝误动关键数据。

---

## 📄 开源许可证

本项目基于 [MIT License](LICENSE) 开源。
欢迎提 Issue 与 PR，一起打造更优雅的 Windows 开发者空间治理体系！
