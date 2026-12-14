# Implementation Plan: Web 出卷界面（003）

**Branch**: `003-web-ui` | **Spec**: `specs/003-web-ui/spec.md` | **Date**: 2026-12-14

## 技术形态

- **Flask 单进程 + Jinja2 服务端渲染**：没有 SPA、没有 npm、没有构建链。Flask 只做路由/表单/文件响应；
  组卷与渲染**原样调用** `selection` / `assembly` / `render`（渲染层零改动）。
- **应用工厂** `create_app(*, data_dir=None, out_dir=None, pdf_converter=None)`：`data_dir` / `out_dir`
  可注入，测试不写仓库里的 `out/`；`pdf_converter` 可注入，测试不依赖本机是否装 LibreOffice。
- **产物目录** `out/papers/`（已在 `.gitignore` 的 `out/` 下）：`<id>.json` 是事实来源，
  `<id>.docx` / `<id>.pdf` 是可重建缓存。
- **PDF 预览**：`web/pdf.py` 探测 `soffice`（Windows 优先 `soffice.com`，它会等转换结束），
  用一次性 `-env:UserInstallation` 用户目录跑 `--headless --convert-to pdf`，输出移到
  `out/papers/<id>.pdf`；失败/超时返回 `False`，界面降级 HTML 近似预览并标注。
- **HTMX**：本地 vendor `static/htmx.min.js`；只用于「改卷型/册次时自动刷新默认范围」
  （`GET /scope` 返回一个小片段）。表单提交与下载都是普通 HTTP，关掉 JS 也能走通。

## 文件

| 文件 | 作用 |
|---|---|
| `src/teacher_tiku/web/__init__.py` | 导出 `create_app` |
| `src/teacher_tiku/web/app.py` | 路由、表单校验、产物读写、中文错误 |
| `src/teacher_tiku/web/pdf.py` | LibreOffice 探测与 docx→pdf 转换（可注入替身） |
| `src/teacher_tiku/web/templates/*.html` | `base` / `index` / `preview` / `missing` / `papers` / `error` |
| `src/teacher_tiku/web/static/htmx.min.js` | 本地 HTMX（离线可用，不引 CDN） |
| `src/teacher_tiku/cli/main.py` | 新增 `web` 子命令（`--host` / `--port`） |
| `tests/test_web.py` | 先红后绿的界面测试 |
| `pyproject.toml` | 只新增 `flask` 一个运行依赖 |

## Test Strategy

`tests/test_web.py` 先写、先跑红（`ModuleNotFoundError: teacher_tiku.web`），再实现转绿。测试不碰
`data/` 与 `out/`：`data_copy` fixture 复制到 `tmp_path`，`out_dir` 也指向 `tmp_path`。

- **M0 / US1**：首页默认范围来自配比（改 `default_units` 后默认值跟着变）、示例卷 → 下载 `.docx`
  → python-docx 重开断言段落数 > 0、真实数据期中 → 中文缺题页点名 T13/T14/T16、单元卷/坏学年
  → 中文表单错误且不出现堆栈。
- **M1 / US2**：注入假转换器断言预览嵌入 PDF 且只转换一次、注入失败转换器断言降级文案、
  历史页倒序、未知编号中文 404、`.docx` 下载头的 `filename*=UTF-8''`。
- **硬规则**：逐页断言禁用词（`Paper JSON`/`seed`/`draft`/`题库`/`profile`/`YAML`/`approved`/
  `rejected`/`pydantic`）、固定按钮文案、无本机绝对路径、静态 HTMX 可访问且不是 CDN。
- 样式全部内联在 `base.html`，页面本身即可自包含，快照不需要二次打包。

## Constitution Check

- **I. Test-First**：`tests/test_web.py` 先于 `web/` 存在；PR 描述贴红（模块缺失）与绿（全绿）两段输出。
- **II. 打印精度优先**：本 feature 不改渲染与版式；PDF 预览只用于「先看一眼」，界面与 comments
  明确标注近似预览，打印仍以 Word/WPS 实纸验收为准。
- **III. 无证据不下结论**：LibreOffice 转 PDF 在本机实测通过才写「预览可用」；失败路径有降级与测试。
- **IV. 单人维护优先**：只新增 `flask` 一个依赖；HTMX 是静态文件，无 npm、无构建、无数据库。
- **V. 规格先行**：本目录的 spec / plan / tasks 先于代码；`data/`、`render/`、`.specify/` 不动。

## 已定边界

删题/换题（M2）、部署与口令（M3）、答案版导出、手机适配不在本轮；六下无数据属已知数据缺口。
