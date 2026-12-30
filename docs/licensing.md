# 许可说明与公开仓库检查清单

本文解释 lawdoc 的许可结构，方便使用者判断自己是否需要购买商业许可，也供项目维护者在把仓库推到 GitHub 前逐项核对。**本文是通俗说明，正式权利义务以 [`LICENSE`](../LICENSE)、[`COMMERCIAL_LICENSE.md`](../COMMERCIAL_LICENSE.md) 与 [`CLA.md`](../CLA.md) 原文为准。**

## 1. 许可结构一句话

- **自有代码**：双许可 —— 默认按 **GNU AGPL-3.0**（`LICENSE`）开源；不愿/不能履行 AGPL 义务的，向作者取得单独的**商业许可**（`COMMERCIAL_LICENSE.md`）。
- **上游组件**：`upstream/mqc-nlv-2.5.0/` 与 `studio/vendor/mqc-*` 是上游「新诉讼可视化」**v2.5.0** 的 **MIT** 代码，原样保留、不修改、不改许可，版权与 MIT 声明见各自 `LICENSE`、`NOTICE`、`PROVENANCE.md`。
- **刻意不碰上游 v3.0.0+**：上游自 v3.0.0 起改为 `AGPL-3.0-only`（且本项目的自有功能若照抄上游新版本实现，权属也会变复杂）。上游取用边界写在 `PROVENANCE.md` 的「规则边界」一节，修改代码时同样适用。

> 许可证兼容关系：MIT 代码可以被合并进 AGPL-3.0 项目，只要保留原 MIT 版权声明与许可文本（MIT 条款已允许再许可/再分发）。所以「本项目整体 AGPL-3.0」+「上游目录保留 MIT」是成立的，二者不冲突。

## 2. AGPL-3.0 对使用者的实际义务（通俗版）

以下属于 **AGPL 义务范围内**的常见情形：

| 你的做法 | 是否需要履行 AGPL 义务 | 要点 |
| --- | --- | --- |
| 下载下来本地研究、学习、自己用（不给别人） | 不用对外做什么 | 自由使用，随便改 |
| 律师团队内部署一套，内部几个人用，不对外 | 通常不触发「提供源代码」义务 | AGPL 的源码义务主要因「向第三方分发」或「通过网络提供服务」触发 |
| 修改后把软件/镜像卖或拷给客户（分发） | **是** | 整体（含你的修改部分）需按 AGPL 授权、附源码与许可文本 |
| 改完后放到网上对外提供 SaaS 服务 | **是（AGPL 第 13 条，比 GPL 更严的地方就在这）** | 即使你没有把安装包发给别人，只要外部用户通过网络用到你修改后的版本，就要向这些用户提供对应源代码 |
| 在你自己的闭源产品里嵌入 lawdoc 自有代码再对外卖 | **是（除非买商业许可）** | 组合后的作品整体受 AGPL 约束 |

想完全绕开上面这些义务 —— 比如闭源二次分发、把 lawdoc 塞进自家闭源商业产品、或者改完对外提供 SaaS 但绝不公开自己的代码 —— 就需要 **商业许可**（见 `COMMERCIAL_LICENSE.md` 第 3 节）。

### 关于「用代码里的 key 锁死商业许可」

本项目**不在代码里做商业授权 key 校验**。纯自托管代码一旦公开，任何本地 key 校验都能被删掉，挡不住侵权反而把源码搞复杂。商业许可靠 `LICENSE` + 合同 + 权利主张约束，不靠软件锁。代码里的 `api_key` 只用于**用户调用自己的大模型/向量接口**（BYOK）。

## 3. 上游与第三方组件许可清单

以下依赖许可信息于 2026-12-30 从 PyPI JSON 元数据 / 仓库内 `LICENSE` 文件逐项核实（未核实的不写）：

### 上游自带（仓库内随附）

| 组件 | 位置 | 许可 | 说明 |
| --- | --- | --- | --- |
| 新诉讼可视化（mqc）v2.5.0 排版/时间轴引擎 | `upstream/mqc-nlv-2.5.0/` | **MIT** | Copyright (c) 2026 缪奇川 (Miao Qichuan)，声明见 `upstream/mqc-nlv-2.5.0/LICENSE`、`NOTICE` |
| 同上（复制进工作台的运行副本） | `studio/vendor/mqc-litigation-visual-redraw/`、`studio/vendor/mqc-timeline-master/` | **MIT** | 已各自附带 `LICENSE`（与上游原文一致） |
| 本地向量模型 bge-small-zh-v1.5（ONNX 量化版） | `studio/models/bge-small-zh/` | **MIT** | Copyright (c) 2023 Beijing Academy of Artificial Intelligence (BAAI)，上游 huggingface.co/BAAI/bge-small-zh-v1.5 |

### Python 直接依赖

| 包 | 用途 | 许可（PyPI 元数据核实） | 备注 |
| --- | --- | --- | --- |
| fastapi 0.128.8 | Web 框架 | MIT | 宽松许可，闭源可用 |
| uvicorn 0.30.6 | ASGI 服务器 | BSD-3-Clause | 宽松许可 |
| python-multipart 0.0.20 | 文件上传表单解析 | Apache-2.0 | 宽松许可 |
| httpx 0.28.1 | 调用 LLM/embed/易佳智点接口 | BSD-3-Clause | 宽松许可 |
| websockets | WebSocket | BSD-3-Clause | 宽松许可 |
| python-docx 1.2.0 | 生成 Word 文书 | MIT | 宽松许可 |
| openpyxl 3.1.5 | 生成 Excel（底稿表等） | MIT | 宽松许可 |
| pypdf 4.3.1 | PDF 文本层抽取（首选） | BSD-3-Clause | 宽松许可 |
| python-pptx | PPT 材料读取 | MIT | 宽松许可 |
| **pymupdf（`import fitz`）** | PDF 兜底解析与扫描页渲染 | **双许可：AGPL-3.0 或 Artifex 商业许可** | **闭源商用特别注意**，见下文专门一节 |
| rapidocr-onnxruntime | 本地中文 OCR（纯 CPU） | Apache-2.0 | 宽松许可（其调用的模型权重请一并核对上游发布说明） |
| tokenizers 0.21.1 | bge 分词 | Apache-2.0 | 宽松许可 |
| cairosvg（根目录 `requirements.txt`，CLI 侧可选依赖） | SVG 转图片（图表预览） | **LGPL-3.0-or-later** | 闭源商业分发以动态链接方式使用通常可行，但需保留其许可与版权声明、允许用户替换该库 |

Node 侧依赖只有根目录 `package.json` 的 `docx`（npm 包，**MIT**，生成 docx 用）。

### 外部运行组件（不随仓库分发，但部署时会用到）

- **中文字体**：仓库不内嵌字体文件，Dockerfile 里 apt 安装的 `fonts-noto-cjk` 为 **SIL Open Font License 1.1**；本机部署如用系统宋体/黑体/仿宋，受各自系统许可约束。字体许可证只在再分发字体文件本身时产生义务。
- **poppler（`pdftoppm`）**：仅当设置 `LAWDOC_DISABLE_PYMUPDF=1` 时，作为**独立命令行进程**被调用做扫描页渲染（仓库未内嵌 poppler 二进制；其许可为 GPL-2.0 等，作为外部进程调用不会使你的代码成为其衍生作品，但重新分发 poppler 二进制本身需遵守其 GPL 义务）。

### 关于 PyMuPDF（闭源商业许可客户必读）

`pymupdf` 采用 **AGPL-3.0 / Artifex 商业许可**双许可，上游项目方靠出售 PyMuPDF 商业许可盈利。本项目只在 `studio/main.py` 的 PDF **兜底**分支里用到它（pypdf 抽不出文本或 PDF 结构损坏时 `import fitz` 渲染成图再 OCR）。

因此：

- **按 AGPL-3.0 使用本项目**：PyMuPDF 的 AGPL-3.0 选项与项目许可兼容，正常 `pip install` 使用即可。
- **购买商业许可、希望闭源使用/分发 lawdoc 的客户**：**商业许可只覆盖 lawdoc 自有代码，不覆盖 PyMuPDF。** 你有两个选择：
  1. 自行向 Artifex 取得 PyMuPDF 商业许可；或
  2. 设置环境变量 **`LAWDOC_DISABLE_PYMUPDF=1`**（已支持，见 `.env.example`），代码将完全不导入 PyMuPDF —— 普通文本型 PDF 仍由 pypdf 处理，扫描型 PDF 改由外部 `pdftoppm` 渲染 + OCR。不想冒任何 LGPL/依赖争议的话，也可以从 `studio/requirements.txt` 中删掉 `pymupdf`。

同理，上游 MIT 代码与根目录的 `cairosvg`（LGPL-3.0-or-later，仅在 CLI 图表预览路径使用）按各自许可证执行，不包含在商业许可的「再授权范围」内。

## 4. 商标政策

代码许可不等于品牌授权。以下名称与标识不随 AGPL 或商业许可自动授权用于商业推广：

- 「**lawdoc**」「**法墨**」文字标识与 Logo。
- fork 后自己用、自己内部改：随便叫，没人管。
- fork 后**对外发布、提供商业服务、上架或做宣传**：请换一个你自己的产品名，并删除容易让人误认为「官方版 / 官方授权版」的字样。可以在说明里写「兼容 lawdoc」「基于 lawdoc 开源项目修改」（ nominative use，指明来源的合理使用），但不得暗示官方背书。
- 上游名称（新诉讼可视化 / 缪奇川）只用于来源署名（如 `NOTICE`、`PROVENANCE.md`），不得用于商业宣传暗示其为本项目背书。

## 5. 贡献者许可协议（CLA）机制

- `CLA.md` 约定：向本项目提交代码/文档等贡献，即授予项目方足以**以 AGPL-3.0 与商业许可两种形式再授权你的贡献**的权利。没有这一条，外部贡献者的代码版权仍归贡献者本人，项目方不能合法地把含其贡献的版本卖成闭源商业许可 —— 所以 CLA 是双许可模式能长期成立的前提。
- 自动签署工具用 [`contributor-assistant/github-action`](https://github.com/contributor-assistant/github-action)（`@v2.6.1`），工作流在 `.github/workflows/cla.yml`：
  - 首次开 PR 的账号会收到 bot 评论，在 PR 下回复 `I have read the CLA Document and I hereby sign the CLA` 即视为签署；回复 `recheck` 可重新检查。
  - 签名记录写在 `signatures/cla.json`，**提交到默认分支 `main`**（`branch: 'main'` + `create-file-if-not-exist: true`，文件会自动创建，不需要手动建分支）。
  - 未签署的 PR 检查不通过；仓库必须设置 **Branch protection**（要求 `CLAAssistant` 状态检查通过才能合并），否则作者可以绕开它直接合并。
  - `allowlist` 目前为 `dependabot[bot],renovate[bot],github-actions[bot],bot*`（机器人账号）。建议把**项目维护者自己的 GitHub 账号**也加进 `allowlist`，否则你自己开 PR 也会被要求签署。
  - 认证 token：workflow 同时配置了 `GITHUB_TOKEN` 和 `PERSONAL_ACCESS_TOKEN`（`${{ secrets.PERSONAL_ACCESS_TOKEN }}`）。后者需要在 GitHub 仓库 **Settings → Secrets and variables → Actions** 里手动添加一个 `repo` 权限的 PAT（classic 勾 `repo`；fine-grained 授 Contents 与 Pull requests 读写）——不配的话，CLA 机器人往 `main` 提交的签名文件 commit 不会触发后续 workflow。
- 同一模式下也可以用 DCO（`git commit -s`）+ 明确贡献声明替代 CLA，但本项目选择的是 CLA 方案，不要两套混着解释。

## 6. 开源合规说明

- 仓库源码按 **AGPL-3.0-only 或商业许可** 双许可提供（SPDX: `AGPL-3.0-only OR LicenseRef-Lawdoc-Commercial`），商业许可说明与联系方式见根目录 `COMMERCIAL_LICENSE.md`，联系邮箱 `youyijia@agentmail.to`。
- 签约主体为作者本人（个人名义）；如正式签署商业许可合同，合同落款处写明授权人真实姓名与证件信息即可，仓库文档无需写死真名。
- `.github/workflows/cla.yml` 已配置 CLA 检查；如启用强制合并门禁，请在 GitHub 仓库 Settings → Branches 为 `main` 开启分支保护并要求 `CLAAssistant` 通过，同时在 Actions Secrets 配置用于回写签署文件的 `PERSONAL_ACCESS_TOKEN`。
- 上游 MIT 组件原样保留在 `upstream/`、`studio/vendor/`，其原始 LICENSE 与 `NOTICE`、`PROVENANCE.md` 均已保留，商业许可不覆盖第三方组件的权利。
