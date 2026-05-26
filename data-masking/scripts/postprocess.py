#!/usr/bin/env python3
"""
Data Masking Postprocess Script
目标：将脱敏文件中的编码还原为原始标识符
用法：python postprocess.py <脱敏结果文件> <映射表路径> [选项]
"""

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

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

# 匹配所有编码格式：前缀_xxxx_xxxx
# 支持：ENT / PER / CNT / PRJ / IDC / PSP / BNK / TEL / EML
CODE_PATTERN = re.compile(r'\b(ENT|PER|CNT|PRJ|IDC|PSP|BNK|TEL|EML)_[0-9a-f]+_[0-9a-f]+\b')


def load_mapping(mapping_path):
    """加载映射表，返回 {编码: 原始词} 字典"""
    with open(mapping_path, encoding="utf-8") as f:
        data = json.load(f)
    mappings = data.get("mappings", {})
    # 兼容旧格式：直接是 {编码: 原始词} 的平铺结构
    if not mappings and isinstance(data, dict) and any(
        k.startswith(("ENT_", "PER_", "CNT_", "PRJ_", "IDC_", "PSP_", "BNK_", "TEL_", "EML_")) for k in data
    ):
        mappings = data
    return mappings, data


def restore_text(text, forward_map, partial=False, missing_codes=None):
    """将文本中的编码替换回原始词"""
    def replace_match(m):
        code = m.group()
        if code in forward_map:
            return forward_map[code]
        else:
            if missing_codes is not None:
                missing_codes.add(code)
            if partial:
                return code  # 保留未知编码
            raise KeyError(f"映射表中未找到编码：{code}，使用 --partial 允许跳过")
    return CODE_PATTERN.sub(replace_match, text)


def process_txt(input_path, output_path, forward_map, partial, missing_codes):
    with open(input_path, encoding="utf-8") as f:
        content = f.read()
    restored = restore_text(content, forward_map, partial, missing_codes)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(restored)


def process_csv(input_path, output_path, forward_map, partial, missing_codes):
    with open(input_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    restored_rows = []
    for row in rows:
        restored_rows.append([
            restore_text(cell, forward_map, partial, missing_codes)
            for cell in row
        ])
    with open(output_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerows(restored_rows)


def process_xlsx(input_path, output_path, forward_map, partial, missing_codes):
    if not HAS_OPENPYXL:
        print("[ERROR] 处理 xlsx 需要 openpyxl：pip install openpyxl")
        sys.exit(1)
    wb = openpyxl.load_workbook(input_path)
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and CODE_PATTERN.search(cell.value):
                    cell.value = restore_text(cell.value, forward_map, partial, missing_codes)
    wb.save(output_path)


def process_docx(input_path, output_path, forward_map, partial, missing_codes):
    if not HAS_DOCX:
        print("[ERROR] 处理 docx 需要 python-docx：pip install python-docx")
        sys.exit(1)
    doc = DocxDocument(input_path)
    for para in doc.paragraphs:
        for run in para.runs:
            if CODE_PATTERN.search(run.text):
                run.text = restore_text(run.text, forward_map, partial, missing_codes)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for run in para.runs:
                        if CODE_PATTERN.search(run.text):
                            run.text = restore_text(run.text, forward_map, partial, missing_codes)
    doc.save(output_path)


def process_json(input_path, output_path, forward_map, partial, missing_codes):
    with open(input_path, encoding="utf-8") as f:
        data = json.load(f)

    def restore_value(v):
        if isinstance(v, str):
            return restore_text(v, forward_map, partial, missing_codes)
        elif isinstance(v, dict):
            return {k: restore_value(val) for k, val in v.items()}
        elif isinstance(v, list):
            return [restore_value(item) for item in v]
        return v

    restored = restore_value(data)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(restored, f, ensure_ascii=False, indent=2)


def write_restore_log(mapping_path, output_path, missing_codes, forward_map):
    """在映射表旁生成还原操作审计记录"""
    log_path = Path(mapping_path).with_suffix(".restore_log.json")
    log_data = {
        "restored_at": datetime.now().isoformat(),
        "restored_file": str(output_path),
        "total_codes_in_map": len(forward_map),
        "missing_codes": list(missing_codes),
        "missing_count": len(missing_codes),
        "status": "partial" if missing_codes else "complete"
    }
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(log_data, f, ensure_ascii=False, indent=2)
    return log_path


def main():
    parser = argparse.ArgumentParser(description="数据还原工具（postprocess）")
    parser.add_argument("input", help="脱敏结果文件路径")
    parser.add_argument("mapping", help="映射表路径（preprocess 生成的 JSON）")
    parser.add_argument("--output", help="还原后输出路径")
    parser.add_argument("--partial", action="store_true",
                        help="允许部分还原：映射表中找不到的编码保留原样（不报错）")
    args = parser.parse_args()

    input_path = Path(args.input)
    mapping_path = Path(args.mapping)

    if not input_path.exists():
        print(f"[ERROR] 输入文件不存在：{input_path}")
        sys.exit(1)
    if not mapping_path.exists():
        print(f"[ERROR] 映射表不存在：{mapping_path}")
        sys.exit(1)

    ext = input_path.suffix.lower()
    supported = {".txt", ".csv", ".xlsx", ".docx", ".json"}
    if ext not in supported:
        print(f"[ERROR] 不支持的格式：{ext}")
        sys.exit(1)

    if args.output:
        output_path = Path(args.output)
    else:
        output_path = input_path.with_stem(input_path.stem + "_restored")

    # 加载映射表
    try:
        forward_map, meta = load_mapping(mapping_path)
    except Exception as e:
        print(f"[ERROR] 映射表解析失败：{e}")
        sys.exit(1)

    print(f"\n── Data Masking Postprocess ────────────────")
    print(f"  脱敏文件:   {input_path}")
    print(f"  映射表:     {mapping_path}")
    print(f"  输出文件:   {output_path}")
    print(f"  映射条目:   {len(forward_map)} 个")
    print(f"  原始会话:   {meta.get('session_id', 'N/A')}")
    print(f"  部分还原:   {'是' if args.partial else '否'}")
    print(f"────────────────────────────────────────────\n")

    missing_codes = set()

    try:
        if ext == ".txt":
            process_txt(input_path, output_path, forward_map, args.partial, missing_codes)
        elif ext == ".csv":
            process_csv(input_path, output_path, forward_map, args.partial, missing_codes)
        elif ext == ".xlsx":
            process_xlsx(input_path, output_path, forward_map, args.partial, missing_codes)
        elif ext == ".docx":
            process_docx(input_path, output_path, forward_map, args.partial, missing_codes)
        elif ext == ".json":
            process_json(input_path, output_path, forward_map, args.partial, missing_codes)
    except KeyError as e:
        print(f"\n[ERROR] {e}")
        print("[提示] 添加 --partial 参数可跳过未知编码继续还原")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n[中止] 用户中断，输出文件可能不完整")
        sys.exit(0)

    # 写入还原审计日志
    log_path = write_restore_log(mapping_path, output_path, missing_codes, forward_map)

    print(f"[完成] 还原文件：{output_path}")
    if missing_codes:
        print(f"[警告] 有 {len(missing_codes)} 个编码在映射表中未找到：")
        for code in sorted(missing_codes):
            print(f"  {code}")
    print(f"[审计] 还原日志：{log_path}\n")


if __name__ == "__main__":
    main()
