# 本地静态资源

## htmx 1.9.12（`htmx.min.js`）

- 版本：htmx 1.9.12（`htmx.org`），未修改，原样 vendor 后提交，离线可用。
- 来源：<https://unpkg.com/htmx.org@1.9.12/dist/htmx.min.js>
  （npm 包 `htmx.org@1.9.12`，同一份文件）
- 许可证：BSD-2-Clause，见 <https://github.com/bigskysoftware/htmx/blob/v1.9.12/LICENSE>
- 为什么内置：`docs/adr/0003-本机Web界面.md` 定了 v1 不联网、不用 CDN、不引 npm；
  文件校验值可用 `npm view htmx.org@1.9.12 dist.integrity` 复核。
- 用途：只用于「改卷型/册次时刷新范围默认值」（`GET /scope`）。表单提交、预览、
  下载都是普通 HTTP；关掉 JS 也能走完整流程（spec FR-009）。

升级 htmx 时：替换本文件、更新本页的版本与来源、跑一遍 `tests/test_web.py`。
