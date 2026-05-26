#!/usr/bin/env python3
"""
Data Masking Preprocess Script
目标：脱敏（标识符替换）+ 映射表生成 + 审计日志 + 检查点支持
用法：python preprocess.py <输入文件> [选项]
"""

import argparse
import csv
import hashlib
import json
import os
import re
import secrets
import sys
from datetime import datetime
from pathlib import Path

TOKEN_HEX_LEN = 16

# ── 可选依赖（运行时检测）──────────────────────────────────────────
try:
    import openpyxl
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

try:
    from docx import Document as DocxDocument
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False

# ── 内置中文常见姓氏（用于人名识别）──────────────────────────────
COMMON_SURNAMES = set(
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
    "戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐"
    "费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄"
    "和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董粱"
    "杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍"
    "万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程"
)

# ── 公司/组织关键词 ────────────────────────────────────────────────
ORG_SUFFIXES = re.compile(
    r'[\u4e00-\u9fa5]{2,10}(?:公司|集团|有限公司|股份有限公司|控股|物流|科技|'
    r'集团股份|合伙企业|事务所|协会|基金|投资|实业|贸易|国际|供应链|仓储|运输)'
)

# ── 合同/项目编号 ──────────────────────────────────────────────────
CONTRACT_PATTERN = re.compile(r'\b[A-Z]{1,4}[-_]?\d{4,12}\b')
PROJECT_PATTERN = re.compile(r'(?:项目|工程|标的)\s*[：:]\s*([\u4e00-\u9fa5A-Za-z0-9]{2,20})')

# ── 高敏感证件 / 账号类型 ───────────────────────────────────────────
# 中国居民身份证：18位，末位可为X
ID_CARD_PATTERN = re.compile(r'\b([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])\b')

# 中国护照：E/G/D/S/P 开头 + 8位数字
PASSPORT_CN_PATTERN = re.compile(r'\b([EGDSPegdsp][A-Za-z]?\d{7,8})\b')

# 外国护照：宽泛匹配，字母开头 + 6-12位字母数字（避免误匹配需结合上下文关键词）
PASSPORT_FOREIGN_PATTERN = re.compile(
    r'(?:护照|passport|Passport)[号码\s:：#]*([A-Z]{1,2}\d{6,9})',
    re.IGNORECASE
)

# 银行卡号：16-19位连续数字（支持空格/短横分隔的标准格式）
BANK_CARD_PATTERN = re.compile(
    r'\b(\d{4}[\s\-]?\d{4}[\s\-]?\d{4}[\s\-]?\d{4}(?:[\s\-]?\d{1,3})?)\b'
)

# 手机号：1开头11位（可选+86前缀）
PHONE_PATTERN = re.compile(r'(?<!\d)(\+?86[\s\-]?)?1[3-9]\d{9}(?!\d)')

# 电子邮箱
EMAIL_PATTERN = re.compile(r'\b[\w.+-]+@[\w-]+\.[\w.-]+\b')


def load_or_create_salt(script_dir, salt_file=None):
    """
    Load or create the deterministic salt.

    Public releases must not ship with a real workspace.salt. On first local run,
    this function creates one. Teams that need consistent placeholders across
    machines can pass --salt-file to point at an internally shared salt file.
    """
    salt_path = Path(salt_file).expanduser() if salt_file else Path(script_dir) / "workspace.salt"
    if salt_path.exists():
        return salt_path.read_text(encoding="utf-8").strip()
    salt_path.parent.mkdir(parents=True, exist_ok=True)
    salt = secrets.token_hex(32)
    salt_path.write_text(salt, encoding="utf-8")
    print(f"[初始化] 已生成工作区盐值：{salt_path}")
    print("[提示]   请妥善保管此文件；公开发布版不应包含真实 salt。")
    print("[提示]   团队如需跨机器保持同一占位符，可用 --salt-file 指向内部共享 salt。\n")
    print("[局限]   本脚本只处理显式传入的文件；如需 prompt 级脱敏，")
    print("[局限]   请在编排层 gateway 入口或外部代理层拦截模型请求。\n")
    return salt


def derive_token(original, prefix, salt):
    """
    哈希派生编码：相同 original + 相同 salt → 永远相同的编码。
    格式：PREFIX_xxxxxxxx_xxxxxxxx（截取 SHA256 前16位十六进制）
    """
    digest = hashlib.sha256(f"{salt}::{original}".encode("utf-8")).hexdigest()
    token = digest[:TOKEN_HEX_LEN]
    return f"{prefix}{token[:8]}_{token[8:16]}"


def load_custom_entities(script_dir):
    """从 custom_entities.txt 加载用户自定义词表"""
    custom_path = Path(script_dir) / "custom_entities.txt"
    if not custom_path.exists():
        return []
    with open(custom_path, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip() and not line.startswith("#")]


def _luhn_idcard(id_str):
    """
    中国居民身份证第18位校验码验证。
    通过校验可大幅减少18位纯数字串的误识别。
    """
    if len(id_str) != 18:
        return False
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    check_map = '10X98765432'
    try:
        total = sum(int(id_str[i]) * weights[i] for i in range(17))
        return check_map[total % 11] == id_str[17].upper()
    except (ValueError, IndexError):
        return False


def _luhn_bankcard(digits):
    """
    Luhn 算法验证银行卡号。
    标准国际银行卡号均满足 Luhn 校验，可有效过滤随机数字串。
    """
    try:
        nums = [int(d) for d in digits]
        nums.reverse()
        total = 0
        for i, n in enumerate(nums):
            if i % 2 == 1:
                n *= 2
                if n > 9:
                    n -= 9
            total += n
        return total % 10 == 0
    except ValueError:
        return False


def build_entity_map(text_corpus, custom_entities, entity_types, salt, existing_map=None):
    """
    扫描语料，构建 {编码: 原始词} 映射。
    existing_map 用于检查点恢复场景，避免重复编码。
    """
    reverse_map = {}  # 原始词 → 编码
    forward_map = {}  # 编码 → 原始词

    if existing_map:
        forward_map = existing_map.copy()
        reverse_map = {v: k for k, v in forward_map.items()}

    def register(token_type, original):
        if original in reverse_map:
            return reverse_map[original]
        code = derive_token(original, token_type, salt)
        forward_map[code] = original
        reverse_map[original] = code
        return code

    combined_text = "\n".join(text_corpus) if isinstance(text_corpus, list) else text_corpus

    # 1. 用户自定义词表（最高优先级）
    for word in custom_entities:
        if word in combined_text:
            register("ENT_", word)

    # 2. 公司/组织识别
    if "company" in entity_types:
        for match in ORG_SUFFIXES.finditer(combined_text):
            register("ENT_", match.group())

    # 3. 人名识别（姓氏 + 1-3字名）
    if "person" in entity_types:
        person_pattern = re.compile(
            r'(?<![^\s，。、：:「」【】\n])([' + ''.join(COMMON_SURNAMES) + r'][^\s，。、：:「」【】\n]{1,3})'
        )
        for match in person_pattern.finditer(combined_text):
            candidate = match.group(1)
            if 2 <= len(candidate) <= 4 and not re.search(r'[A-Za-z0-9]', candidate):
                register("PER_", candidate)

    # 4. 合同编号
    if "contract" in entity_types:
        for match in CONTRACT_PATTERN.finditer(combined_text):
            register("CNT_", match.group())

    # 5. 项目名称
    if "project" in entity_types:
        for match in PROJECT_PATTERN.finditer(combined_text):
            register("PRJ_", match.group(1))

    # 6. 身份证号
    if "idcard" in entity_types:
        for match in ID_CARD_PATTERN.finditer(combined_text):
            val = match.group(1).upper()
            if _luhn_idcard(val):          # 校验码验证，减少误匹配
                register("IDC_", val)

    # 7. 护照号（中国 + 外国）
    if "passport" in entity_types:
        for match in PASSPORT_CN_PATTERN.finditer(combined_text):
            register("PSP_", match.group(1).upper())
        for match in PASSPORT_FOREIGN_PATTERN.finditer(combined_text):
            register("PSP_", match.group(1).upper())

    # 8. 银行卡号（已登记为身份证的跳过，避免18位数字双重命中）
    if "bankcard" in entity_types:
        already_idcard = set(reverse_map.keys())  # 此时 IDC_ 已注册完毕
        for match in BANK_CARD_PATTERN.finditer(combined_text):
            digits = re.sub(r'[\s\-]', '', match.group(1))
            if digits in already_idcard:
                continue   # 已是身份证，不重复登记为银行卡
            if 16 <= len(digits) <= 19 and _luhn_bankcard(digits):
                register("BNK_", digits)

    # 9. 手机号（同时注册原始串和归一化串，确保+86前缀格式也能完整替换）
    if "phone" in entity_types:
        for match in PHONE_PATTERN.finditer(combined_text):
            raw = match.group()                          # 原始字符串，含+86空格等
            digits = re.sub(r'[\s\-+]', '', raw)
            if digits.startswith("86") and len(digits) == 13:
                digits = digits[2:]
            code = derive_token(digits, "TEL_", salt)
            forward_map[code] = digits
            reverse_map[digits] = code
            # 额外注册原始串（如 +8613987654321），确保含前缀格式也被替换
            if raw != digits and raw not in reverse_map:
                reverse_map[raw] = code

    # 10. 电子邮箱
    if "email" in entity_types:
        for match in EMAIL_PATTERN.finditer(combined_text):
            register("EML_", match.group().lower())

    return forward_map, reverse_map


def apply_masking(text, reverse_map):
    """对单段文本应用替换，返回脱敏后文本"""
    # 按词长降序排列，避免短词先替换导致长词匹配失败
    for original in sorted(reverse_map.keys(), key=len, reverse=True):
        if original in text:
            text = text.replace(original, reverse_map[original])
    return text


def _is_sensitive_number(cell_str, reverse_map):
    """
    判断一个纯数字字符串是否命中了敏感映射表。
    身份证/银行卡/手机号都是纯数字，不能被"数值跳过"逻辑拦截。
    """
    normalized = re.sub(r'[\s\-+]', '', cell_str)
    # 去+86前缀后检查手机号
    if normalized.startswith("86") and len(normalized) == 13:
        normalized_tel = normalized[2:]
    else:
        normalized_tel = normalized
    return (cell_str in reverse_map or
            normalized in reverse_map or
            normalized_tel in reverse_map)


# ── 格式处理器 ──────────────────────────────────────────────────────

def process_txt(input_path, output_path, reverse_map, checkpoint):
    with open(input_path, encoding="utf-8") as f:
        lines = f.readlines()
    start = checkpoint.get("last_line", 0)
    results = checkpoint.get("lines", lines[:start])
    for i, line in enumerate(lines[start:], start=start):
        results.append(apply_masking(line, reverse_map))
        if (i + 1) % 100 == 0:
            checkpoint["last_line"] = i + 1
            checkpoint["lines"] = results
            _save_checkpoint(output_path, checkpoint)
    with open(output_path, "w", encoding="utf-8") as f:
        f.writelines(results)


def process_csv(input_path, output_path, reverse_map, checkpoint):
    with open(input_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)
    start = checkpoint.get("last_row", 0)
    results = checkpoint.get("rows", rows[:start])
    for i, row in enumerate(rows[start:], start=start):
        masked_row = []
        for cell in row:
            cell = str(cell)
            # 纯数值跳过——但身份证/银行卡/手机号等命中映射表的除外
            try:
                float(cell.replace(",", ""))
                if _is_sensitive_number(cell, reverse_map):
                    masked_row.append(apply_masking(cell, reverse_map))
                else:
                    masked_row.append(cell)  # 普通业务数字保留
            except (ValueError, AttributeError):
                masked_row.append(apply_masking(cell, reverse_map))
        results.append(masked_row)
        if (i + 1) % 100 == 0:
            checkpoint["last_row"] = i + 1
            checkpoint["rows"] = results
            _save_checkpoint(output_path, checkpoint)
    with open(output_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerows(results)


def process_xlsx(input_path, output_path, reverse_map, checkpoint):
    if not HAS_OPENPYXL:
        print("[ERROR] 处理 xlsx 需要 openpyxl：pip install openpyxl")
        sys.exit(1)
    wb = openpyxl.load_workbook(input_path)
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                val = str(cell.value)
                if isinstance(cell.value, (int, float)):
                    # xlsx 数字单元格：只在命中映射表时替换（证件号等）
                    if _is_sensitive_number(val, reverse_map):
                        cell.value = apply_masking(val, reverse_map)
                elif isinstance(cell.value, str):
                    cell.value = apply_masking(cell.value, reverse_map)
    wb.save(output_path)


def process_docx(input_path, output_path, reverse_map, checkpoint):
    if not HAS_DOCX:
        print("[ERROR] 处理 docx 需要 python-docx：pip install python-docx")
        sys.exit(1)
    doc = DocxDocument(input_path)
    for para in doc.paragraphs:
        for run in para.runs:
            run.text = apply_masking(run.text, reverse_map)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for run in para.runs:
                        run.text = apply_masking(run.text, reverse_map)
    doc.save(output_path)


def process_json(input_path, output_path, reverse_map, checkpoint):
    with open(input_path, encoding="utf-8") as f:
        data = json.load(f)

    def mask_value(v):
        if isinstance(v, str):
            return apply_masking(v, reverse_map)
        elif isinstance(v, dict):
            return {k: mask_value(val) for k, val in v.items()}
        elif isinstance(v, list):
            return [mask_value(item) for item in v]
        return v

    masked = mask_value(data)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(masked, f, ensure_ascii=False, indent=2)


# ── 检查点工具 ──────────────────────────────────────────────────────

def _checkpoint_path(output_path):
    return str(output_path) + ".checkpoint.json"


def _save_checkpoint(output_path, data):
    with open(_checkpoint_path(output_path), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def _load_checkpoint(output_path):
    cp = _checkpoint_path(output_path)
    if os.path.exists(cp):
        with open(cp, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _clear_checkpoint(output_path):
    cp = _checkpoint_path(output_path)
    if os.path.exists(cp):
        os.remove(cp)


# ── 主流程 ──────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="数据脱敏工具（preprocess）")
    parser.add_argument("input", help="输入文件路径")
    parser.add_argument("--output", help="脱敏输出文件路径")
    parser.add_argument("--mapping", help="映射表保存路径")
    parser.add_argument("--session", help="会话名称（审计用）")
    parser.add_argument("--entities", default="company,person,contract,idcard,passport,bankcard,phone,email",
                        help="脱敏实体类型，逗号分隔（company/person/contract/project/idcard/passport/bankcard/phone/email）")
    parser.add_argument("--salt-file", help="盐值文件路径；团队共享占位符时使用，默认 scripts/workspace.salt")
    parser.add_argument("--dry-run", action="store_true", help="预览识别结果，不执行替换")
    parser.add_argument("--resume", action="store_true", help="从检查点恢复处理")
    parser.add_argument("--audit-log", help="查看指定映射表的审计信息")
    args = parser.parse_args()

    # 审计查询模式
    if args.audit_log:
        if not os.path.exists(args.audit_log):
            print(f"[ERROR] 映射表不存在：{args.audit_log}")
            sys.exit(1)
        with open(args.audit_log, encoding="utf-8") as f:
            m = json.load(f)
        print(f"\n── 审计信息 ────────────────────────")
        print(f"  会话ID:     {m.get('session_id', 'N/A')}")
        print(f"  创建时间:   {m.get('created_at', 'N/A')}")
        print(f"  源文件:     {m.get('source_file', 'N/A')}")
        print(f"  处理状态:   {m.get('status', 'N/A')}")
        print(f"  实体数量:   {m.get('entity_count', 0)} 个")
        print(f"  实体类型:   {m.get('entity_types', 'N/A')}")
        print(f"────────────────────────────────────\n")
        return

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"[ERROR] 输入文件不存在：{input_path}")
        sys.exit(1)

    ext = input_path.suffix.lower()
    supported = {".txt", ".csv", ".xlsx", ".docx", ".json"}
    if ext not in supported:
        print(f"[ERROR] 不支持的文件格式：{ext}，支持：{supported}")
        sys.exit(1)

    # 默认输出路径
    if args.output:
        output_path = Path(args.output)
    else:
        output_path = input_path.with_stem(input_path.stem + "_masked")

    # 会话ID
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_id = args.session or f"mask_{ts}"

    # 映射表路径
    mapping_path = Path(args.mapping) if args.mapping else Path(f"mapping_{session_id}.json")

    entity_types = [e.strip() for e in args.entities.split(",")]
    script_dir = Path(__file__).parent
    custom_entities = load_custom_entities(script_dir)
    salt = load_or_create_salt(script_dir, args.salt_file)

    print(f"\n── Data Masking Preprocess ─────────────────")
    print(f"  输入文件:   {input_path}")
    print(f"  输出文件:   {output_path}")
    print(f"  映射表:     {mapping_path}")
    print(f"  会话ID:     {session_id}")
    print(f"  识别类型:   {entity_types}")
    print(f"  自定义词:   {len(custom_entities)} 个")
    print(f"────────────────────────────────────────────\n")

    # 读取文本语料（用于实体识别）
    corpus = []
    if ext == ".txt":
        corpus = [open(input_path, encoding="utf-8").read()]
    elif ext == ".csv":
        with open(input_path, encoding="utf-8-sig") as f:
            corpus = [" ".join(row) for row in csv.reader(f)]
    elif ext == ".xlsx":
        if HAS_OPENPYXL:
            wb = openpyxl.load_workbook(input_path)
            for sheet in wb.worksheets:
                for row in sheet.iter_rows(values_only=True):
                    corpus.append(" ".join(str(c) for c in row if c is not None))
    elif ext == ".docx":
        if HAS_DOCX:
            doc = DocxDocument(input_path)
            corpus = [p.text for p in doc.paragraphs]
    elif ext == ".json":
        corpus = [open(input_path, encoding="utf-8").read()]

    # 构建映射
    existing_map = {}
    if args.resume and mapping_path.exists():
        with open(mapping_path, encoding="utf-8") as f:
            saved = json.load(f)
            existing_map = saved.get("mappings", {})
        print(f"[RESUME] 已加载已有映射表，{len(existing_map)} 个实体")

    forward_map, reverse_map = build_entity_map(
        corpus, custom_entities, entity_types, salt, existing_map
    )

    print(f"[识别完成] 共发现 {len(forward_map)} 个需脱敏实体\n")

    if args.dry_run:
        print("── 预览识别结果（--dry-run 模式，不执行替换）──")
        for code, original in forward_map.items():
            print(f"  {original:20s}  →  {code}")
        return

    # 保存映射表
    mapping_data = {
        "session_id": session_id,
        "created_at": datetime.now().isoformat(),
        "source_file": str(input_path),
        "entity_count": len(forward_map),
        "entity_types": entity_types,
        "custom_entity_count": len(custom_entities),
        "salt_file": str(Path(args.salt_file).expanduser()) if args.salt_file else str(script_dir / "workspace.salt"),
        "status": "processing",
        "mappings": forward_map
    }
    with open(mapping_path, "w", encoding="utf-8") as f:
        json.dump(mapping_data, f, ensure_ascii=False, indent=2)
    print(f"[映射表] 已保存：{mapping_path}")

    # 执行脱敏
    checkpoint = _load_checkpoint(output_path) if args.resume else {}
    try:
        if ext == ".txt":
            process_txt(input_path, output_path, reverse_map, checkpoint)
        elif ext == ".csv":
            process_csv(input_path, output_path, reverse_map, checkpoint)
        elif ext == ".xlsx":
            process_xlsx(input_path, output_path, reverse_map, checkpoint)
        elif ext == ".docx":
            process_docx(input_path, output_path, reverse_map, checkpoint)
        elif ext == ".json":
            process_json(input_path, output_path, reverse_map, checkpoint)
    except KeyboardInterrupt:
        print("\n[中止] 用户中断，检查点已保存，使用 --resume 恢复")
        sys.exit(0)

    # 更新映射表状态
    mapping_data["status"] = "completed"
    mapping_data["output_file"] = str(output_path)
    mapping_data["completed_at"] = datetime.now().isoformat()
    with open(mapping_path, "w", encoding="utf-8") as f:
        json.dump(mapping_data, f, ensure_ascii=False, indent=2)

    _clear_checkpoint(output_path)

    print(f"\n[完成] 脱敏文件：{output_path}")
    print(f"[完成] 映射表：{mapping_path}")
    print("[提示] 映射表请妥善保存，还原时需要用到；不要发送给外部模型。")
    print("[提示] salt 文件用于未来稳定生成占位符；如需团队一致性，请通过内部受控渠道共享。\n")


if __name__ == "__main__":
    main()
