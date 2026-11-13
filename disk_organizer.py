import os
import sys
import argparse
import shutil
import json
import time
import datetime
import subprocess

# Ensure UTF-8 output
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

# Protected roots or files that should never be moved
PROTECTED_ENTITIES = {
    "$recycle.bin",
    "system volume information",
    "recovery",
    "windowsapps",
    "wpsystem",
    "pagefile.sys",
    "hiberfil.sys",
    "swapfile.sys",
    "dumpstack.log",
    "msocache",
    "config.msi",
    "deliveryoptimization"
}

# Default Category Taxonomy based on PARA + Johnny.Decimal
TAXONOMY_RULES = {
    "00_System_Relocated": {
        "desc": "系统级映射与跨盘外迁目录",
        "keywords": ["appdata_relocated", "cici", "deliveryoptimization", "chromeuserdata", "edgedata"],
        "junction_required": True
    },
    "01_Workspaces": {
        "desc": "代码工作区、开发工程与自动化项目",
        "keywords": ["antigravity_", "agent-reach", "agent_cockpit", "autoclaw", "collector_core", 
                     "creditdaddy", "fb-ad-library-research", "hydrogen-store", "hypit", "qdoer", 
                     "qoder", "reddit-hermes-kit", "shopify_vault", "主题开发", "功能模块代码集合", 
                     "哈机密工作区", "战火英雄", "纪元律动", "谢多多", "qw+work", "workbuddy", "1030amehsa", "1030amesha_geo_dev"],
        "junction_required": True  # 开发项目通常有路径依赖，建立 Junction 保险
    },
    "02_Business_Vault": {
        "desc": "商业运营、社媒电商资产与文档库",
        "keywords": ["amesha_", "dewellx", "dewell_xhs", "foxmail", "personal_life", "亚马逊运营", "数据", "商业运营资料库"],
        "junction_required": False
    },
    "03_Apps_Runtime": {
        "desc": "绿色软件、运行时环境与开发工具链",
        "keywords": ["antigravity ide", "apps", "clash", "codex.cc", "everything", "gemini cli", "hermes", 
                     "leidian", "minimax", "multica", "new-api", "node.js", "phonetool", "potplayer", 
                     "powertoys", "program files", "programs", "pyauto", "trae", "typora", "veee", 
                     "vscode", "winrar", "wps8.16", "火绒安全", "wifi密码软件", "ccswitch", "todesk", "tools"],
        "junction_required": True  # 软件运行时必须保留 Junction 避免路径断裂
    },
    "04_Media_Entertainment": {
        "desc": "影视剧集、单机游戏与多媒体娱乐资产",
        "keywords": ["video", "视频", "音乐", "dead cells", "fc小霸王", "game"],
        "junction_required": False
    },
    "05_Downloads_Inbox": {
        "desc": "各端离散下载集水池与临时交换区",
        "keywords": ["baidunetdiskdownload", "downloads", "downloads_hub", "wps下载", "wps云盘", "wps缓存", "夸克下载", "下载", "tmp"],
        "junction_required": False
    }
}

LEDGER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".audit_ledgers")

def get_ledger_path():
    os.makedirs(LEDGER_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(LEDGER_DIR, f"migration_ledger_{ts}.json")

def is_junction(path):
    if not os.path.exists(path):
        return False
    try:
        return bool(os.lstat(path).st_file_attributes & 0x0400)
    except Exception:
        return False

def create_junction(link_path, target_path):
    cmd = f'cmd /c mklink /J "{link_path}" "{target_path}"'
    ret = subprocess.run(cmd, shell=True, capture_output=True, text=True, errors="replace")
    return ret.returncode == 0, ret.stdout.strip() or ret.stderr.strip()

def analyze_drive(drive="D:"):
    drive = drive.rstrip("\\") + "\\"
    print("=" * 70)
    print(f"【磁盘文件与目录架构智能梳理分析: {drive}】")
    print("=" * 70)

    try:
        entries = os.listdir(drive)
    except Exception as e:
        print(f"❌ 无法读取驱动器 {drive}: {e}")
        return

    plan = {cat: [] for cat in TAXONOMY_RULES}
    unclassified = []
    protected = []

    for name in entries:
        full_path = os.path.join(drive, name)
        low_name = name.lower()

        if low_name in PROTECTED_ENTITIES or name.startswith("$"):
            protected.append((name, full_path))
            continue

        if is_junction(full_path):
            continue

        matched_cat = None
        for cat, rule in TAXONOMY_RULES.items():
            for kw in rule["keywords"]:
                if kw in low_name:
                    matched_cat = cat
                    break
            if matched_cat:
                break

        if matched_cat:
            plan[matched_cat].append((name, full_path, TAXONOMY_RULES[matched_cat]["junction_required"]))
        else:
            unclassified.append((name, full_path))

    total_matched = sum(len(v) for v in plan.values())
    print(f"📊 扫描完成: 发现目录/实体 {len(entries)} 个 | 命中规范归类: {total_matched} 个 | 待定/未知: {len(unclassified)} 个 | 系统保护: {len(protected)} 个\n")

    for cat, items in plan.items():
        if not items:
            continue
        rule = TAXONOMY_RULES[cat]
        print(f"📁 目标分类: [{cat}] - {rule['desc']} (共 {len(items)} 项)")
        for name, _, req_junc in items[:6]:
            junc_tag = "🔗 [保留原位Junction联接]" if req_junc else "📦 [纯物理安全移入]"
            print(f"   ├─ {name:<30} {junc_tag}")
        if len(items) > 6:
            print(f"   └─ ... 及其余 {len(items)-6} 项")
        print()

    if unclassified:
        print(f"⚠️ [未自动归类目录/文件 (建议保持原状或人工复核)]: 共 {len(unclassified)} 项")
        for name, _ in unclassified[:10]:
            print(f"   • {name}")
        if len(unclassified) > 10:
            print(f"   • ... 等其余 {len(unclassified)-10} 项")
        print()

def execute_organize(drive="D:", category=None, dry_run=True):
    drive = drive.rstrip("\\") + "\\"
    print("=" * 70)
    print(f"【磁盘文件与目录架构执行组织】")
    print(f"  目标盘符: {drive} | 范围: {category or '所有标准分类'}")
    print(f"  模式: {'⚠️ [Dry-Run 预览模式 - 不修改任何文件]' if dry_run else '🚀 [真实执行模式 (附带可逆账本与Junction保留)]'}")
    print("=" * 70)

    try:
        entries = os.listdir(drive)
    except Exception as e:
        print(f"❌ 无法读取驱动器 {drive}: {e}")
        return

    to_move = []
    for name in entries:
        full_path = os.path.join(drive, name)
        low_name = name.lower()

        if low_name in PROTECTED_ENTITIES or name.startswith("$") or is_junction(full_path):
            continue

        for cat, rule in TAXONOMY_RULES.items():
            if category and cat != category:
                continue
            matched = False
            for kw in rule["keywords"]:
                if kw in low_name:
                    matched = True
                    break
            if matched:
                dest_dir = os.path.join(drive, cat)
                dest_path = os.path.join(dest_dir, name)
                to_move.append({
                    "name": name,
                    "src": full_path,
                    "dst": dest_path,
                    "dest_dir": dest_dir,
                    "cat": cat,
                    "junction_required": rule["junction_required"]
                })
                break

    if not to_move:
        print("未发现需要移动的目录。")
        return

    print(f"拟组织移动条目: 共 {len(to_move)} 项\n")
    if dry_run:
        for item in to_move:
            junc_tag = "🔗 [将建立Junction]" if item["junction_required"] else "📦 [纯物理移动]"
            print(f"  [计划] {item['src']}  ===>  {item['dst']}  {junc_tag}")
        print("\n💡 提示: 运行添加 `--execute` 参数即可正式安全执行并生成可逆事务账本。")
        return

    # Real execution with ledger
    ledger_file = get_ledger_path()
    ledger_data = {
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "drive": drive,
        "actions": []
    }

    success_cnt = 0
    fail_cnt = 0

    for item in to_move:
        src = item["src"]
        dst = item["dst"]
        dest_dir = item["dest_dir"]
        req_junc = item["junction_required"]

        os.makedirs(dest_dir, exist_ok=True)
        if os.path.exists(dst):
            print(f"  ⚠️ 跳过已存在的目标: {dst}")
            continue

        try:
            print(f"  正在迁移: {item['name']} ...")
            shutil.move(src, dst)
            action_record = {
                "name": item["name"],
                "src": src,
                "dst": dst,
                "junction_created": False
            }

            if req_junc:
                ok, msg = create_junction(src, dst)
                if ok:
                    print(f"  ✅ 已创建 Junction: {src} <<==>> {dst}")
                    action_record["junction_created"] = True
                else:
                    print(f"  ⚠️ Junction 创建异常: {msg}")

            ledger_data["actions"].append(action_record)
            success_cnt += 1
        except Exception as e:
            print(f"  ❌ 迁移失败 [{item['name']}]: {e}")
            fail_cnt += 1

    with open(ledger_file, "w", encoding="utf-8") as f:
        json.dump(ledger_data, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 70)
    print(f"【组织任务完成对账报告】")
    print(f"  成功: {success_cnt} 项 | 失败: {fail_cnt} 项")
    print(f"  可逆事务账本已持久化: {os.path.basename(ledger_file)}")
    print(f"  如需一键还原撤销，运行: python scripts/disk_organizer.py rollback --ledger \"{os.path.basename(ledger_file)}\"")
    print("=" * 70)

def rollback(ledger_filename):
    if not os.path.isabs(ledger_filename):
        ledger_path = os.path.join(LEDGER_DIR, ledger_filename)
    else:
        ledger_path = ledger_filename

    if not os.path.exists(ledger_path):
        print(f"❌ 找不到指定的事务账本文件: {ledger_path}")
        return

    with open(ledger_path, "r", encoding="utf-8") as f:
        ledger_data = json.load(f)

    print("=" * 70)
    print(f"【一键安全回滚事务: {os.path.basename(ledger_path)}】")
    print(f"执行时间: {ledger_data.get('timestamp')}")
    print("=" * 70)

    actions = ledger_data.get("actions", [])
    success_cnt = 0
    for act in reversed(actions):
        src = act["src"]  # 原始位置
        dst = act["dst"]  # 搬迁后的位置
        junc = act.get("junction_created", False)

        print(f"正在回滚: {act['name']} ...")
        if junc and is_junction(src):
            try:
                os.rmdir(src)
                print(f"  🗑️ 已清除 Junction: {src}")
            except Exception as e:
                print(f"  ⚠️ 清除 Junction 失败: {e}")

        if os.path.exists(dst) and not os.path.exists(src):
            try:
                shutil.move(dst, src)
                print(f"  ✅ 已恢复至原始位置: {src}")
                success_cnt += 1
            except Exception as e:
                print(f"  ❌ 恢复失败: {e}")

    print(f"\n✅ 回滚完成！共成功恢复 {success_cnt} 个目录。")

def main():
    parser = argparse.ArgumentParser(description="Smart Disk Organizer v1.0 (Agentic 磁盘文件与目录智能整理专家)")
    subparsers = parser.add_subparsers(dest="command")

    # 1. analyze
    an_parser = subparsers.add_parser("analyze", help="驱动器智能分类与归纳分析")
    an_parser.add_argument("--drive", default="D:", help="目标盘符，默认 D:")

    # 2. organize
    org_parser = subparsers.add_parser("organize", help="执行文件与目录归类迁移")
    org_parser.add_argument("--drive", default="D:", help="目标盘符，默认 D:")
    org_parser.add_argument("--category", choices=list(TAXONOMY_RULES.keys()), help="限定只整理特定分类")
    org_parser.add_argument("--execute", action="store_true", help="确认真实执行(默认是试运行 dry-run)")

    # 3. rollback
    rb_parser = subparsers.add_parser("rollback", help="基于事务账本一键回滚撤销")
    rb_parser.add_argument("--ledger", required=True, help="账本文件名或完整路径")

    args = parser.parse_args()

    if args.command == "analyze":
        analyze_drive(drive=args.drive)
    elif args.command == "organize":
        execute_organize(drive=args.drive, category=args.category, dry_run=not args.execute)
    elif args.command == "rollback":
        rollback(args.ledger)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
