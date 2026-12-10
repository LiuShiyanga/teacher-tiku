# spike：python-docx 能不能排出可打印的小学语文卷面

这是 [LSYE-9] 的技术验证，**可丢弃代码**：不接主依赖、不进 `src/`、验证完可以整个删掉。
目的只有一个：在写业务代码之前，用真实 `.docx` + 渲染量取，回答「python-docx + Word 到底排不排得出卷子」。

## 文件

| 文件 | 作用 |
|---|---|
| `build_sample.py` | 生成全部样例：`sample-paper.docx`（完整样卷）、`measurement.docx`（测量页）、`crosspage-*.docx`（跨页场景）、`fields-*.docx`（页码域）、`capacity.docx`（A4 容量） |
| `measure_pdf.py` | 把 PDF 光栅化成 200dpi，量格子边长/四线间距/答题线条数、检查跨页是否切开、读页脚页码 |
| `test_layout.py` | 21 条 OOXML 结构断言（`eastAsia`、`cantSplit`/`keepNext`、页码域、边框、固定列宽、行高） |
| `collect_report.py` | 跑一遍全部量取，写 `out/measurements.json` |
| `word_export.vbs` | 想用本机 Word 导 PDF 的尝试（本机被环境挡住，见下） |

## 复现

```powershell
# 1) Python 依赖：python-docx 1.2、lxml、Pillow；numpy/pypdf 装在 .deps/（spike 自带，不进主依赖）
$env:PYTHONUTF8 = "1"
python build_sample.py all
python test_layout.py                     # 21 passed

# 2) docx -> pdf（LibreOffice 26.2，headless）
$profileUri = "file:///" + ((Resolve-Path .lo-profile).Path -replace '\\','/')
soffice --headless --norestore "-env:UserInstallation=$profileUri" --convert-to pdf --outdir out out\*.docx

# 3) 量取（工具路径按本机实际情况给）
$env:PDFTOPPM = "C:\...\poppler\Library\bin\pdftoppm.exe"
$env:PDFINFO  = "C:\...\poppler\Library\bin\pdfinfo.exe"
python collect_report.py                  # 输出并写 out/measurements.json
```

`out/` 是产物目录，不进 git。

## 量取结果（200dpi 光栅，LibreOffice 26.2 渲染）

| 项 | 实测 | 结论 |
|---|---|---|
| A4 | 21.01 × 29.71 cm | ✅ |
| 田字格 1.5cm | 外框 15.24 × 14.99 mm；上下半格 7.37 / 7.62 mm；左右半格 7.49 / 7.49 mm | ✅（+0.24mm 来自 1pt 外框线宽，在 ADR 的 ≤1mm 内） |
| 米字格 1.5cm | 外框/十字同上；**对角线墨迹占比 0.054（=0，LibreOffice 不渲染 `w:tl2br/tr2bl`）** | ⚠️ 结构对，渲染未证 |
| 四线三格 0.30cm | 三格 2.98 / 2.98 / 2.98 mm，宽 11.99 cm | ✅ |
| 四线三格 0.40cm | 三格 4.00 / 4.00 / 4.00 mm | ✅ |
| 答题横线 | 空格下划线：整行只画出 1–2 个字符长；段落底边框 ×2 无 `between`：1 条；+`between`：2 条；表格行 ×2：2 条 | ⚠️ 用表格行 |
| 跨页（田字格） | 无护栏：第 1 页 2 条格线 + 第 2 页 2 条 → 被切开；有护栏：第 1 页 0 条 + 第 2 页 3 条（完整一行） | ✅ 护栏有效（LO） |
| 页码域 | 3 页版页脚「第 X 页 共 3 页」；删成 2 页后「第 X 页 共 2 页」 | ✅（渲染时更新；Word 缓存行为需人工） |
| A4 容量 | 一页可用 25.71 cm；一年级样例（5 大题 + 12 行 0.9cm 答题线 + 1 行 4 个田字格）占 23.36 cm，余 2.35 cm ≈ 2.6 行 | ✅ |

## 已知限制（不要当成已验证）

1. **LibreOffice 不渲染米字格对角线**：`w:tcBorders/w:tl2br|tr2bl` 写进了 XML（结构断言通过），但 LO 26.2 转 PDF 后完全看不到斜线。Word 是否渲染必须在 Word 里确认。
2. **本机 Word COM 自动化被环境拒绝**：`New-Object -ComObject Word.Application` 报 `0x80080005 CO_E_SERVER_EXEC_FAILURE`；`cscript word_export.vbs` 报「Loading your settings failed (Access is denied.)」。所以本次**没有**用 Word 真机渲染，PDF 全部来自 LibreOffice。另外 LibreOffice 的分页/行高与 Word 有差异，像素级数值只能当近似。
3. **自动量取只看几何**：量得到边长、线数、页数，量不出「好不好看」「声调有没有被遮住」这类视觉判断。声调在 D1（精确行距 10.5pt）/D2（最小行距 14pt）两版里都没被裁，但 Word 的精确行距会裁字，必须人工复核。
4. 换字体（楷体/黑体/仿宋）只验证了 `w:eastAsia` 属性存在和本机字体齐全（宋体/黑体/楷体/仿宋/微软雅黑都在），缺字体时的回退行为没测。

## 需要人来做（Word / WPS / 打印）

1. 用 Word 打开 `out/sample-paper.docx`：无「文件已损坏/需要修复」提示；田字格、拼音行比例正常。
2. 用最低支持版本 WPS 再开一次，对照是否有字体替换或格线错位。
3. A4 100% 打印一页，量田字格边长与答题线间距，记录实测值（ADR 要求 ≤1mm）。
4. 在页尾题目上手动增删一行、再删一道题：看格子是否被切开、页脚页码/总页数是否重算。
5. 在缺楷体/宋体的机器上打开一次（或临时改名系统字体），记录回退效果。
