# Implementation Plan: Web 出卷界面（003）

**Branch**: `003-web-ui` | **Spec**: `specs/003-web-ui/spec.md` | **Date**: 2026-12-14

## 技术形态

- **Flask 单进程 + Jinja2 服务端渲染**：没有 SPA、没有 npm、没有构建链。Flask 只做路由/表单/文件响应；
  组卷与渲染**原样调用** `selection` / `assembly` / `render`（渲染层零改动）。
- **应用工厂** `create_app(*, data_dir=None, out_dir=None, today=None)`：`data_dir` / `out_dir`
  可注入，测试不写仓库里的 `out/`、不依赖本机日期或外部工具。
- **产物目录** `out/papers/`（已在 `.gitignore` 的 `out/` 下）：`<id>.json` 是事实来源，
  `<id>.docx` 是可重建缓存。
- **文字版内容预览**：预览页只读 `paper.json` 同步渲染文字版题目清单（含阅读材料正文、拼音提示、
  作答区提示），不依赖外部转换工具；页面顶部明确提示「这里是内容预览，不含格线/分页；排版请以下载的 Word 为准」。
  PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准。
- **HTMX**：本地 vendor `static/htmx.min.js`；只用于「改卷型/册次时自动刷新默认范围」
  （`GET /scope` 返回一个小片段）。表单提交与下载都是普通 HTTP，关掉 JS 也能走通。

## 文件

| 文件 | 作用 |
|---|---|
| `src/teacher_tiku/web/__init__.py` | 导出 `create_app` |
| `src/teacher_tiku/web/app.py` | 路由、表单校验、产物读写、中文错误 |
| `src/teacher_tiku/web/templates/*.html` | `base` / `index` / `preview` / `missing` / `papers` / `error` |
| `src/teacher_tiku/web/static/htmx.min.js` | 本地 HTMX（离线可用，不引 CDN） |
| `src/teacher_tiku/cli/main.py` | 新增 `web` 子命令（`--host` / `--port`） |
| `tests/test_web.py` | 先红后绿的界面测试 |
| `pyproject.toml` | 只新增 `flask` 一个**直接**运行依赖（连带 6 个纯 Python 传递依赖，见 Complexity Tracking） |

原 `src/teacher_tiku/web/pdf.py` 已删除（PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准）。

## Test Strategy

`tests/test_web.py` 先写、先跑红（`ModuleNotFoundError: teacher_tiku.web`），再实现转绿。测试不碰
`data/` 与 `out/`：`data_copy` fixture 复制到 `tmp_path`，`out_dir` 也指向 `tmp_path`。

- **M0 / US1**：首页默认范围来自配比（改 `default_units` 后默认值跟着变）、示例卷 → 下载 `.docx`
  → python-docx 重开断言段落数 > 0、真实数据期中 → 中文缺题页点名 T13/T14/T16、单元卷/坏学年
  → 中文表单错误且不出现堆栈。
- **M1 / US2**：预览页 200 且含材料正文、拼音提示、作答区提示与「这里是内容预览，不含格线/分页；排版请以下载的 Word 为准」；
  `/paper/<id>/pdf` 与 `/paper/<id>/status` 返回 404 且 `web/app.py` 不再引用 pdf 模块（源码扫描）；
  历史页倒序、未知编号中文 404、`.docx` 下载头的 `filename*=UTF-8''`。
  PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准。
- **硬规则**：逐页断言禁用词（`Paper JSON`/`seed`/`draft`/`题库`/`profile`/`YAML`/`approved`/
  `rejected`/`pydantic`）、固定按钮文案、无本机绝对路径、静态 HTMX 可访问且不是 CDN。
- 样式全部内联在 `base.html`，页面本身即可自包含，快照不需要二次打包。

## Constitution Check

- **I. Test-First**：`tests/test_web.py` 先于 `web/` 存在；PR 描述贴红（模块缺失）与绿（全绿）两段输出。
- **II. 打印精度优先**：本 feature 不改渲染与版式；预览只是文字版内容预览，页面明确提示
  「这里是内容预览，不含格线/分页；排版请以下载的 Word 为准」，打印仍以 Word/WPS 实纸验收为准。
  PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准。
- **III. 无证据不下结论**：预览页同步返回文字版内容有测试与实测；PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准。
- **IV. 单人维护优先**：新增 `flask` 一个直接依赖，连带 **6 个纯 Python 传递依赖**
  （werkzeug / jinja2 / markupsafe / itsdangerous / click / blinker）；它替代的手工工作与取舍见
  `docs/adr/0003-本机Web界面.md` §3 和下方 Complexity Tracking。HTMX 是静态文件，无 npm、无构建、无数据库。
- **V. 规格先行**：本目录的 spec / plan / tasks 先于代码；`data/`、`render/`、`.specify/` 不动。

## Complexity Tracking

| 复杂度 | 它替代了多少手工工作 | 怎么兜住 / 退路 |
|---|---|---|
| Flask + 6 个纯 Python 传递依赖 | 表单解析、路由与 303、`send_file` 下载（含 RFC 5987 中文名）、Jinja2 自动转义、静态文件、`app.test_client()` 六类手写与自测工作 | `uv.lock` 锁版本；全部纯 Python、无系统库、无守护进程；删掉 `web/` 与 `flask` 即回到纯 CLI（ADR 0003 §7） |
| 多一个 `web/` 层 | 老师不敲命令也能出卷 | 硬规则 9 + AST 源码扫描测试：`web/` 不得 `import docx` / `lxml`，卷面逻辑只有 `render/` 一份 |
| 同源校验与「只绑本机」默认值 | 本机界面的 CSRF / 暴露面 | 默认 `127.0.0.1`；表单 POST 校验 `Origin`（非本机来源 403）；`--host` 非回环时启动告警；不做账号与鉴权（ADR 0003 §4） |

## 已定边界

删题/换题（M2）、部署与口令（M3）、答案版导出、手机适配不在本轮；六下无数据属已知数据缺口。
