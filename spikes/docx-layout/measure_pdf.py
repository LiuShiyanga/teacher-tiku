"""把 .docx 用 LibreOffice 转 PDF，再在 200dpi 光栅上量尺寸：格子边长、四线间距、答题线条数。

这是 spike 的量取脚本，不是产品代码。只处理 build_sample.py 产出的测量页/跨页页。
依赖：pdftoppm + pdftotext（poppler）、Pillow、numpy（numpy 装在 .deps/ 里）。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEPS = HERE / ".deps"
if DEPS.exists():
    sys.path.insert(0, str(DEPS))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

DPI = 200
PX_PER_CM = DPI / 2.54
PDFTOPPM = os.environ.get("PDFTOPPM") or shutil.which("pdftoppm") or ""
PDFINFO = os.environ.get("PDFINFO") or shutil.which("pdfinfo") or ""
SOFFICE = os.environ.get("SOFFICE") or ""

INK_THRESHOLD = 170


def _require(tool, name):
    if not tool:
        raise SystemExit(f"找不到 {name}，请用环境变量指定（见 README）")


def convert_to_pdf(docx_path, out_dir):
    _require(SOFFICE, "soffice")
    profile = HERE / ".lo-profile"
    profile_uri = "file:///" + str(profile).replace("\\", "/")
    subprocess.run(
        [SOFFICE, "--headless", "--norestore",
         f"-env:UserInstallation={profile_uri}",
         "--convert-to", "pdf", "--outdir", str(out_dir), str(docx_path)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return Path(out_dir) / (Path(docx_path).stem + ".pdf")


def pdf_page_count(pdf_path):
    result = subprocess.run([PDFINFO, str(pdf_path)], capture_output=True)
    text = (result.stdout or b"").decode("utf-8", errors="replace")
    m = re.search(r"Pages:\s+(\d+)", text)
    return int(m.group(1)) if m else 1


def rasterize(pdf_path, page, dpi=DPI):
    _require(PDFTOPPM, "pdftoppm")
    prefix = str(Path(pdf_path).parent / f"_raster_{Path(pdf_path).stem}_p{page}")
    subprocess.run(
        [PDFTOPPM, "-r", str(dpi), "-png", "-f", str(page), "-l", str(page),
         str(pdf_path), prefix],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    candidates = sorted(Path(prefix).parent.glob(Path(prefix).name + "-*.png"))
    if not candidates:
        raise SystemExit(f"pdftoppm 没有产出图片: {prefix}-*.png")
    image = Image.open(candidates[-1]).convert("L")
    return np.asarray(image) < INK_THRESHOLD


def _runs(one_dim_mask, min_len):
    idx = np.flatnonzero(one_dim_mask)
    if idx.size == 0:
        return []
    breaks = np.where(np.diff(idx) > 1)[0]
    starts = np.r_[idx[0], idx[breaks + 1]]
    ends = np.r_[idx[breaks], idx[-1]]
    return [(int(s), int(e)) for s, e in zip(starts, ends) if e - s + 1 >= min_len]


def detect_hlines(mask, min_len_px):
    """返回 [(y中心, x0, x1)]，只保留长度 >= min_len_px 的连续墨迹。"""
    hits = []
    for y in range(mask.shape[0]):
        runs = _runs(mask[y], min_len_px)
        if runs:
            x0, x1 = max(runs, key=lambda r: r[1] - r[0])
            hits.append((y, x0, x1))
    return _dedupe(_group(hits, axis="h"))


def detect_vlines(mask, min_len_px):
    hits = []
    for x in range(mask.shape[1]):
        for (y0, y1) in _runs(mask[:, x], min_len_px):
            hits.append((x, y0, y1))
    return _dedupe(_group_segments(hits))


def _group_segments(hits):
    """按 x 相邻 + 纵向范围相近，把同一条竖线占的几列合成一条。"""
    if not hits:
        return []
    # 先按纵向范围排序，再按 x 合并：同一根竖线占的几列才会相邻
    hits.sort(key=lambda h: (h[1], h[2], h[0]))
    groups = [[hits[0]]]
    for item in hits[1:]:
        prev = groups[-1][-1]
        if item[0] - prev[0] <= 4 and abs(item[1] - prev[1]) <= 6 and abs(item[2] - prev[2]) <= 6:
            groups[-1].append(item)
        else:
            groups.append([item])
    lines = []
    for group in groups:
        lines.append({
            "pos": float(np.mean([g[0] for g in group])),
            "start": float(np.median([g[1] for g in group])),
            "end": float(np.median([g[2] for g in group])),
            "thickness": len(group),
        })
    return lines


def _group(hits, axis):
    """把相邻扫描行/列合成一条线：同一条线占 2-4 个像素。"""
    if not hits:
        return []
    hits.sort()
    groups = [[hits[0]]]
    for item in hits[1:]:
        if item[0] - groups[-1][-1][0] <= 2:
            groups[-1].append(item)
        else:
            groups.append([item])
    lines = []
    for group in groups:
        centers = [g[0] for g in group]
        starts = [g[1] for g in group]
        ends = [g[2] for g in group]
        lines.append({
            "pos": float(np.mean(centers)),
            "start": float(np.median(starts)),
            "end": float(np.median(ends)),
            "thickness": len(group),
        })
    return lines


def _dedupe(lines, tol_px=4.0):
    """抗锯齿会让一条 1pt 的线落成两三个只差 1px 的线簇，合并掉。"""
    merged = []
    for line in sorted(lines, key=lambda l: l["pos"]):
        overlap = 0.0
        if merged:
            prev = merged[-1]
            lo = max(prev["start"], line["start"])
            hi = min(prev["end"], line["end"])
            shorter = min(prev["end"] - prev["start"], line["end"] - line["start"])
            overlap = (hi - lo) / shorter if shorter > 0 else 0.0
        if merged and line["pos"] - merged[-1]["pos"] <= tol_px and overlap > 0.5:
            prev = merged[-1]
            prev["pos"] = (prev["pos"] + line["pos"]) / 2
            prev["start"] = min(prev["start"], line["start"])
            prev["end"] = max(prev["end"], line["end"])
        else:
            merged.append(dict(line))
    return merged


def mm(px):
    return round(px / PX_PER_CM * 10, 2)


def group_lines(lines, gap_px):
    """按 y 间距把线分块（块内相邻线间距 < gap_px）。"""
    groups = []
    for line in sorted(lines, key=lambda l: l["pos"]):
        if groups and line["pos"] - groups[-1][-1]["pos"] <= gap_px:
            groups[-1].append(line)
        else:
            groups.append([line])
    return groups


def complete_grid(hlines, vlines):
    """在一组横线里找 1.5cm 格子的上/中/下三条，并量格子边长。"""
    grid_lines = [l for l in hlines if 1.35 <= (l["end"] - l["start"]) / PX_PER_CM <= 1.65]
    result = []
    used = set()
    for i, top in enumerate(grid_lines):
        if i in used:
            continue
        same_x = [j for j, l in enumerate(grid_lines)
                  if j > i and abs(l["start"] - top["start"]) < 3
                  and abs(l["end"] - top["end"]) < 3]
        if len(same_x) < 2:
            continue
        j, k = same_x[0], same_x[1]
        middle, bottom = grid_lines[j], grid_lines[k]
        gap1 = middle["pos"] - top["pos"]
        gap2 = bottom["pos"] - middle["pos"]
        vs = sorted([v for v in vlines
                     if abs(v["start"] - top["pos"]) < 4 and abs(v["end"] - bottom["pos"]) < 4],
                    key=lambda v: v["pos"])
        result.append({
            "x0": top["start"],
            "x1": top["end"],
            "y0": top["pos"],
            "y1": bottom["pos"],
            "width_mm": mm(top["end"] - top["start"]),
            "height_mm": mm(bottom["pos"] - top["pos"]),
            "row_gap_mm": [mm(gap1), mm(gap2)],
            "vlines": len(vs),
            "cell_gap_mm": [mm(b["pos"] - a["pos"]) for a, b in zip(vs, vs[1:])],
        })
        used.update({i, j, k})
    return result


def diagonal_dark_ratio(mask, box, samples=120):
    """在 2×2 格框上采样两条整格对角线上的墨迹占比（米字格应接近 1.0）。"""
    x0 = int(box["x0"])
    x1 = int(box["x1"])
    y0, y1 = int(box["y0"]), int(box["y1"])
    dark = 0
    for t in np.linspace(0.02, 0.98, samples):
        for (xa, ya), (xb, yb) in (((x0, y0), (x1, y1)), ((x1, y0), (x0, y1))):
            x = int(xa + (xb - xa) * t)
            y = int(ya + (yb - ya) * t)
            if mask[max(0, y - 1):y + 2, max(0, x - 1):x + 2].any():
                dark += 1
    return round(dark / (2 * samples), 3)


def _cluster_by_gap(groups, gap_px):
    clusters = []
    for group in sorted(groups, key=lambda g: g["y_cm"] * PX_PER_CM):
        if clusters and group["y_cm"] * PX_PER_CM - clusters[-1][-1]["y_cm"] * PX_PER_CM <= gap_px:
            clusters[-1].append(group)
        else:
            clusters.append([group])
    return clusters


def analyze_measurement(pdf_path):
    mask = rasterize(pdf_path, 1)
    height_px, width_px = mask.shape
    hlines = detect_hlines(mask, int(0.6 * PX_PER_CM))
    vlines = detect_vlines(mask, int(0.6 * PX_PER_CM))

    grids = complete_grid(hlines, vlines)
    for grid in grids:
        grid["diagonal_ink_ratio"] = diagonal_dark_ratio(mask, grid)

    pinyin_candidates = [l for l in hlines
                         if 11.5 <= (l["end"] - l["start"]) / PX_PER_CM <= 12.5]
    pinyin_groups = []
    for group in group_lines(pinyin_candidates, 0.6 * PX_PER_CM):
        ys = [l["pos"] for l in group]
        pinyin_groups.append({
            "lines": len(group),
            "gaps_mm": [mm(b - a) for a, b in zip(ys, ys[1:])],
            "width_cm": round((group[0]["end"] - group[0]["start"]) / PX_PER_CM, 2),
        })

    long_candidates = [l for l in hlines
                       if (l["end"] - l["start"]) / PX_PER_CM >= 15.0]
    long_groups = []
    for group in group_lines(long_candidates, 0.5 * PX_PER_CM):
        ys = [l["pos"] for l in group]
        long_groups.append({
            "lines": len(group),
            "gaps_mm": [mm(b - a) for a, b in zip(ys, ys[1:])],
            "length_cm": round((group[0]["end"] - group[0]["start"]) / PX_PER_CM, 2),
            "y_cm": round(ys[0] / PX_PER_CM, 2),
        })

    # 测量页上 17cm 横线按 y 分成 3 个区：E2 / E3 / E4（见 build_sample.py 的标签顺序）
    answer_sections = []
    for name, section in zip(
            ["E2 段落底边框（无 between）", "E3 段落底边框 + w:between", "E4 表格行"],
            _cluster_by_gap(long_groups, 1.3 * PX_PER_CM)):
        answer_sections.append({"variant": name,
                                "lines": sum(g["lines"] for g in section)})

    return {
        "page_size_cm": [round(width_px / PX_PER_CM, 2), round(height_px / PX_PER_CM, 2)],
        "grid_boxes": grids,
        "pinyin_groups": pinyin_groups,
        "long_line_groups": long_groups,
        "answer_sections": answer_sections,
        "usable_height_cm": round(height_px / PX_PER_CM - 4.0, 2),
    }


def analyze_capacity(pdf_path):
    """量「一页一年级卷」实际用到的高度：正文墨迹的上下边界（排除页脚）。"""
    mask = rasterize(pdf_path, 1)
    height_px, width_px = mask.shape
    footer_top = height_px - 2.0 * PX_PER_CM
    content = mask[:int(footer_top), :]
    rows = np.flatnonzero(content.any(axis=1))
    hlines = detect_hlines(mask, int(0.6 * PX_PER_CM))
    vlines = detect_vlines(mask, int(0.6 * PX_PER_CM))
    return {
        "page_size_cm": [round(width_px / PX_PER_CM, 2), round(height_px / PX_PER_CM, 2)],
        "content_top_cm": mm(rows[0]) / 10 if rows.size else None,
        "content_bottom_cm": mm(rows[-1]) / 10 if rows.size else None,
        "content_height_cm": round((rows[-1] - rows[0]) / PX_PER_CM, 2) if rows.size else None,
        "grid_boxes": len(complete_grid(hlines, vlines)),
        "answer_lines": len([l for l in hlines
                             if (l["end"] - l["start"]) / PX_PER_CM >= 15.0]),
        "used_of_usable": round((rows[-1] - 2.0 * PX_PER_CM) / PX_PER_CM, 2) if rows.size else None,
    }


def analyze_crosspage(pdf_path):
    """跨页检查：每页上 1.5cm 格子线是 3 条（完整）还是 2 条（被切开）。"""
    pages = {}
    for page in range(1, pdf_page_count(pdf_path) + 1):
        mask = rasterize(pdf_path, page)
        hlines = detect_hlines(mask, int(0.6 * PX_PER_CM))
        row_lines = [l for l in hlines if (l["end"] - l["start"]) / PX_PER_CM >= 4.0]
        complete_rows = 0
        for i in range(len(row_lines) - 2):
            a, b, c = row_lines[i:i + 3]
            gap1 = (b["pos"] - a["pos"]) / PX_PER_CM
            gap2 = (c["pos"] - b["pos"]) / PX_PER_CM
            if (abs(a["start"] - c["start"]) < 4 and abs(a["end"] - c["end"]) < 4
                    and abs(gap1 - 0.75) < 0.08 and abs(gap2 - 0.75) < 0.08):
                complete_rows += 1
        pages[page] = {
            "grid_row_hlines": len(row_lines),
            "complete_grid_rows": complete_rows,
            "first_line_y_cm": round(row_lines[0]["pos"] / PX_PER_CM, 2) if row_lines else None,
        }
    return {"pages": pages}


def analyze_fields(pdf_path):
    from pypdf import PdfReader

    texts = [(page.extract_text() or "") for page in PdfReader(str(pdf_path)).pages]
    pattern = re.compile(r"第\s*\d+\s*页\s*共\s*\d+\s*页")
    footers = []
    for text in texts:
        match = pattern.search(text.replace("\n", " "))
        footers.append(match.group(0) if match else "(未找到页码)")
    return {"page_count": len(texts), "footer_text": footers}


def main(argv):
    pdf = Path(argv[1])
    kind = argv[2] if len(argv) > 2 else "measurement"
    if kind == "measurement":
        data = analyze_measurement(pdf)
    elif kind == "crosspage":
        data = analyze_crosspage(pdf)
    elif kind == "fields":
        data = analyze_fields(pdf)
    elif kind == "capacity":
        data = analyze_capacity(pdf)
    else:
        raise SystemExit(f"unknown kind: {kind}")
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv)
