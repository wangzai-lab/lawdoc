# 来源与许可台账

| 项 | 值 |
| --- | --- |
| 上游仓库 | https://github.com/MiaoQichuan/new-litigation-visualization |
| 取用版本 | tag `v2.5.0` |
| commit | `2920e41ce2a1806d7d6698f713a36c6c5a68e537` |
| 上游许可 | MIT（v2.5.0 及以前；v3.0.0 起改 AGPL-3.0-only） |
| 取用范围 | `plugins/mqc-nlv/skills/` 七个模块 + 根 `LICENSE` |
| 是否改动 | 代码脚本、schema、配置逐字节未改；仅删去不影响运行的上游宣传素材（`assets/longform` 公众号配图、`assets/brand` 作者头像、`assets/modes` 风格画廊、`assets/screenshots` 文档截图、`gallery*.png`），减小分发体积并去除品牌物料 |

## 规矩

- **不引入 v3 代码。** v3.0.0 之后的 commit（含 V0 规范引擎、V8 案件看板、
  V1–V7 的修补）全部是 AGPL-3.0。只允许合入 v2.5.0 及其祖先的代码。
- 上游升到 2.5.x 之前先核对 tag 内容仍是 MIT（看 `LICENSE` 头部）。
- 本仓库自有代码用双许可：AGPL-3.0（`LICENSE`）或单独商业许可（`COMMERCIAL_LICENSE.md`）。
- `studio/vendor/` 下的模块副本已各自附带 `LICENSE`（上游 MIT 原文，与 `upstream/` 内一致）。
- 产物是案件文书与图片，不受上游许可约束；上游的版权声明不得删。

> 注：lawdoc 工作台（`studio/`）运行时只依赖 `studio/vendor/` 下的重画与时间轴两个模块；`upstream/` 主要供 `bin/lawdoc` CLI 与来源核对使用。
