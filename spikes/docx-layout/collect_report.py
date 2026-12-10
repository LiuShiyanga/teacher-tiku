"""跑一遍所有量取，把结果写成 out/measurements.json（附到 issue 评论的证据文件）。

前置：先 python build_sample.py all，再用 LibreOffice 把 out/*.docx 转成 .pdf。
工具路径用环境变量给（本机实测值见 README）。
"""

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / ".deps"))

import measure_pdf as m  # noqa: E402

OUT = HERE / "out"


def main():
    report = {
        "toolchain": {
            "python": sys.version.split()[0],
            "libreoffice": os.environ.get("SOFFICE", ""),
            "measurement_dpi": m.DPI,
        },
        "measurement_page": m.analyze_measurement(OUT / "measurement.pdf"),
        "crosspage_naive": m.analyze_crosspage(OUT / "crosspage-naive.pdf"),
        "crosspage_guarded": m.analyze_crosspage(OUT / "crosspage-guarded.pdf"),
        "fields_before": m.analyze_fields(OUT / "fields-before.pdf"),
        "fields_after": m.analyze_fields(OUT / "fields-after.pdf"),
        "capacity": m.analyze_capacity(OUT / "capacity.pdf"),
        "sample_page_count": m.pdf_page_count(OUT / "sample-paper.pdf"),
    }
    (OUT / "measurements.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
