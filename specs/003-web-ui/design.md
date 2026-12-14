# Design: Web 出卷界面视觉规范（003 第二轮）

**Date**: 2026-12-14 | **Status**: 执行中（同一条分支 `feat/003-web-ui`，不另开 PR）

产品主人反馈：「前端界面太丑了，不符合现代审美」。本轮只做视觉层重做：**不改后端路由、返回码、测试断言**，
保留 HTMX，样式收进单文件 `static/app.css`（≤700 行），图标一律内联 SVG，不引 CDN / 框架 / 外链字体。

参考方向：**现代工具感 + 克制的纸本气质**——浅灰底、纯白卡片、单一品牌蓝、极细分隔线、克制投影；
去掉旧版的米黄纸底、深蓝通栏 topbar、无层级的密集文字。

## Design tokens（落到 CSS 变量，暗色只换值）

| 类别 | 取值 |
|---|---|
| 页面底色 | `#F7F8FA` |
| 卡片/表面 | `#FFFFFF`，1px `#E6E8EC` 描边 |
| 文字主/次 | `#111827` / `#6B7280` |
| 品牌色 | `#2563EB`，hover `#1D4ED8`，浅底 `#EFF4FF` |
| 语义色 | 警示 `#B45309`/底 `#FFFBEB`；错误 `#B91C1C`/底 `#FEF2F2`；成功 `#047857`/底 `#ECFDF5` |
| 圆角 | 卡片 14px、控件 10px、按钮 10px、卷面纸 4px |
| 投影 | `0 1px 2px rgba(16,24,40,.04), 0 8px 24px -12px rgba(16,24,40,.12)` |
| 字号/行高 | 正文 16/1.6；H1 28、H2 20、H3 16；数字 `tabular-nums` |
| 间距 | 4 / 8 / 12 / 16 / 24 / 32 / 48 |
| 字体栈 | `-apple-system, "Segoe UI Variable", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif` |
| 断点 | ≥1024 两栏（预览页右栏 sticky）；≤640 单列、按钮全宽 |
| 动效 | 仅 hover/focus/展开，120–160ms；`prefers-reduced-motion` 关掉 |

暗色 token（`@media (prefers-color-scheme: dark)`，不加切换器）：

| 变量 | 暗色值 |
|---|---|
| `--bg` / `--surface` | `#0B0F17` / `#121826` |
| `--surface-muted` / `--border` | `#182033` / `#232B3A` |
| `--text` / `--muted` | `#E5E7EB` / `#9CA3AF` |
| `--brand` / `--brand-hover` / `--brand-soft` | `#60A5FA` / `#93C5FD` / `#17233B` |
| 语义色 | 警示 `#FBBF24`、错误 `#F87171`、成功 `#34D399`（底同色 12% 深色版） |

对比度：正文 `#111827` / `#FFFFFF` ≈ 16:1；次要文字 `#6B7280` / `#FFFFFF` ≈ 4.8:1（≥4.5:1）；
主按钮白字 / `#2563EB` ≈ 5.2:1；暗色 `#9CA3AF` / `#121826` ≈ 7:1。

## 组件约定

- **导航**：56px 高、白底、hairline 下边框；左侧品牌名 + 图标，右侧「历史试卷」。
- **按钮**：`primary`（品牌蓝实底、白字）与 `ghost`（透明底 + 描边）；40px 高、600 字重；
  `:focus-visible` 用 2px ring（`box-shadow`），不改 outline 颜色；移动端全宽。
- **表单控件**：40px 高、10px 圆角；`select` 自绘 chevron（`background-image` 内联 SVG data URI，
  非外链）；focus 用 2px ring。
- **卡片**：白底、1px 描边、14px 圆角、克制投影；页面间距 24/32/48。
- **提示条**：`role="status"` + `aria-live="polite"`；错误/警示/普通三档语义色。
- **缺题清单**：每项 = 题型名 + 题型编码 chip + `已命中 x / 需要 y` + 6px 细进度条 + `还差 N 道`。
- **空态**：内联 SVG 插画 + 一句话 + 主按钮。
- **预览**：左卷面（白纸 + 投影、4px 圆角），右 sticky 操作栏（下载 / 返回 / 元信息）；
  PDF 加载前显示 skeleton 骨架条，`onload` 后隐藏；无 LibreOffice 时降级 HTML 近似预览并标注。

## 页面要点

1. **首页**：细导航 → H1 + 副标题 → 三步 stepper（`选范围 → 生成 → 下载`）→ 表单卡（两列网格）→
   示例卷降级为 ghost 按钮 + 一行说明。
2. **预览页**：两栏（≤1023 单栏，操作栏前置）；右栏包含下载、返回、年级/卷型/学年/生成时间/题量/满分。
3. **缺题页**：清单卡（进度条 + 还差 N 道），底部一句「请联系维护者补题」+ 主按钮「返回修改」。
4. **历史页**：列表行 hover 浅底，右侧 ghost「下载 Word 试卷」；空态用内联 SVG 插画 + 主按钮。
5. **错误页**：居中卡片 + 返回首页 / 历史试卷。

## 硬约束

- 纯 CSS 单文件 `static/app.css`，≤700 行；无框架、无 CDN、无外链字体或图标。
- 保留 HTMX（本地静态文件），不新增前端依赖；后端路由与返回码不变。
- 现有 `tests/test_web.py` 断言继续绿；新增：模板无外部资源引用、`app.css` 存在且每页引用一次、
  `label for` 关联、提示条 `role="status"`/`aria-live`、CSS 含 `:focus-visible` / reduces-motion / dark token。
- 快照仍内联 CSS、脱离服务可打开；本轮出 4 张：首页（浅色）、首页（暗色）、缺题页、预览页。
