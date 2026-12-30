# 法墨 · 法律文书工作台

[English](README.md) | **简体中文**

**诉讼可视化工作台**

把案件材料整理成有出处的结构化事实底稿，再用固定模板生成文书、证据目录、大事记、时间轴图和交互式案件看板。支持民事诉讼、行政诉讼、行政复议、仲裁、劳动仲裁、强制执行六类程序；每个用户都可以接入自己的大模型和向量接口（BYOK），也可以不接外部平台、纯本地自托管。

![法墨工作台首页](docs/images/01-home.png)

> 本文所有截图均来自本地实际运行的法墨工作台与构建产物。样例为一份业主撤销权纠纷民事起诉状，**已先脱敏再导入**：原告匿名化为「xx」，被告匿名化为「xx臻品第三届业委会」，其他自然人代称「某甲」至「某辛」，精确到日的日期泛化为旬度表述，案号、身份证号、住址、银行账号等全部剔除；全部底稿与 26 个构建产物经敏感信息扫描零残留。

## 工作流程

工作台按六个步骤组织案件：

| 步骤 | 做什么 |
| --- | --- |
| ① 材料 | 上传 txt / md / csv / xlsx / docx / pdf / html / 图片，或直接粘贴文字；表格按行转文字，扫描件/图片走 OCR；随时展开原文核对；内置**条款逐字精确比对与关键数字清单**用于合同审查 |
| ② 事实 | 用所选大模型抽取事实、当事人、日期、金额与证据出处；生成可筛选、可手工修改的事实底稿 |
| ③ 争点 · 关系 | 在已有事实基础上提炼诉讼请求、争议焦点（主张与抗辩对照）和法律关系 |
| ④ 证据 | 按事实里的证据编号自动归并证据清单：证据名称、证明对象、对应事实编号一一对应 |
| ⑤ 生成文书 | 按固定模板一次性生成 docx / xlsx / svg / pptx / html 等产物；每个版本带 digest 和 `manifest.json`，支持在线预览与整包下载 |
| ⑥ 案件看板 | 交互式网页看板，含事实、时间线（可分泳道）、时间轴图、对照矩阵、争点对照、法律关系、证据、疑似重复、待审裁决、统计十个页签 |

两条底线写进了构建逻辑：

- **引文只搬运，不替律师下结论**。抽取的事实标注证据编号和出处位置，系统对引文做原文逐字匹配核验，对不上的标「待核」。当事人信息、法院、落款、页数、质证结论等判断性内容在文书里留白，交给承办人填写。
- **关键数字绝不合并丢失**。事实抽取后去重、跨块合并与出文书前去重一律按去空白后的全文比对，不按前 40/60/160 字截断（句尾 `30日`/`90日` 不同的长条款不会丢）；疑似重复判定与合并接口有服务端硬护栏：期限/金额/比例/账号/具体日期数值不一致时，即使模型判为同一事实也不送模型或判非同一，合并接口直接拒绝（400）。
- **固定模板，版本可核对**。同一底稿再次生成得到同一 digest；修改任何事实后 digest 随之变化，`manifest.json` 记录输入、输出和工具链哈希，可以回查。

## 各功能实拍

### 1. 材料导入与原文查看

一次拖入多份文件或直接粘贴文字，上传后列出字数。点「原文」就地展开这份材料的完整文本，不必下载再看。

![材料导入与原文查看](docs/images/02-materials.png)

**条款精确比对与关键数字核对（在「① 材料」页底部卡片）。** 大模型与向量相似度会把「30日内付款」和「90日内付款」视为高度相似，单靠它们审合同容易漏改。因此材料页内置纯 Python 确定性比对引擎（`studio/clause_diff.py`，全程零大模型调用、不扣平台算力）：

- **两版精确比对**：选择两份已上传材料，或直接粘贴「基准版本」「对照版本」文本，点「两版精确比对」。先按条款编号稳定对齐、再做顺序内相似配对；字符级 diff 只忽略换行空白，其余字符（含数字与标点）逐字比对（`autojunk=False`），并内置无损自检（剥掉高亮标签拼回原文必须逐字符相等）。
- **关键数值变动置顶**：期限（天/工作日/月/年）、金额、比例费率、具体日期、长编号/收款账号按归一数值比对（中文与阿拉伯数字等价：`三十日`= `30日`、`四万五千元`=`45,000元`，仅改写写法不触发误报）。所有数值变动与支付/结算条款文字改动统一置顶红框标出，下方条款配 `<del>`/`<ins>` 高亮。
- **单份关键数字清单**：没有历史版本可比对时，点「生成单份关键数字清单」把含期限、金额、比例或付款约定的条款逐字照录列出，数值原样单列供人工逐项核对。「下载 HTML 报告」可导出完整可打印报告（`POST /api/cases/{cid}/clause-diff/html`）；JSON 接口为 `POST /api/cases/{cid}/clause-diff`（`mode: "diff"` 或 `"register"`）。

### 2. 自带模型与向量（BYOK）

右上角「模型设置」里填 OpenAI 兼容接口地址、API Key 和模型名即可接入自己的模型（DeepSeek、通义、硅基流动、自建 vLLM / Ollama 等）。向量可以选本地 `bge-small-zh`（离线运行，不需要 Key），也可以换成远程 `/v1/embeddings` 接口。

![模型与向量设置（BYOK）](docs/images/03-byok.png)

- **Key 只存在服务端 SQLite**，前端只回显掩码；把掩码原样传回不会覆盖已存密钥。
- 选择「我的大模型」后，抽取、争点分析、AI 修订、疑似重复判定全部走自己的接口，**不扣平台算力**。用本地模型服务时把地址指向自己的 OpenAI 兼容端点即可。
- **SSRF 防护**：接口地址只允许 http/https、不带账号密码；默认拦截 `127.0.0.1`、链路本地 `169.254.x.x` 和云元数据地址，每次请求前复检解析出的 IP。内网私有地址默认放行，确需连本机 `localhost` 时设 `LAWDOC_MODEL_ALLOW_LOCAL=1`。
- **换向量模型自动重算**：切换向量接口或模型后，后台自动重算该用户名下全部案件的向量；向量按模型标签分开存储，不会混用不同模型的向量。

### 3. 事实底稿与出处核对

事实页上方选模型做抽取。下方表格每条事实一行：编号、是否关键、日期（含日期精度：到日 / 到月 / 到年 / 区间）、事项、照录内容、涉及主体、证据编号与条款位置。支持按关键词、主体、类型筛选，也可以只勾「只看关键」。每条事实都能增删改，改完点「保存底稿」落盘。

![事实底稿表格](docs/images/04-facts.png)

点任意一行的「出处」，下方展开对应材料原文卡片，标题标明事实编号、事项、材料编号和定位信息（如下图 `F004 · 公告第三届业委会选举决议 · 出处 M01 第1部分·第一组`），并在原文中把该事实照录内容命中位置用黄色高亮标出，方便逐字核对引文。

![事实出处原文核对](docs/images/05-fact-source.png)

### 4. 诉讼请求与争点对照

「争点 · 关系」页把已有事实交给模型做二次推理，补全诉讼请求、争议焦点和法律关系，结果均可人工修改后保存。下方截图是对脱敏样例底稿做真实推理的结果：系统优先对照起诉状「诉讼请求」章节，保留起诉状原文的 **8 项诉讼请求**（剔除事实与理由段落里混入的非诉请句子），主张人对应「xx」；争点分析归纳出 **5 项争议焦点**，与起诉状针对的五组被诉决定一一对应，法律关系归并为 4 条。

![AI 提炼与诉讼请求](docs/images/06-claims.png)

生成的看板里「争点对照」页签把每个争点整理成卡片，包含要件、主张、对方抗辩、待证 / 审查要点和关联的事实编号（如 `F004`–`F022`）。样例只有起诉状单方材料，被告尚未提交抗辩，「对方抗辩」栏如实显示 `—`，正好标出庭前需要针对对方可能抗辩做预案的位置。

![争点对照看板](docs/images/07-board-issues.png)

### 5. 证据清单自动归并

不用手工把事实誊进 Excel。「证据」页按事实上的证据编号自动汇总：每项证据编号对应哪些事实编号、证明对象是什么（照录事项）、书证状态如何，一眼看清；证据名称取自对应材料名（本样例材料全部来自同一份起诉状，故名称列均为该材料名）。样例 126 项事实中 94 项带证据编号，共归并出 57 个证据编号；改证据编号或事项回到「事实」页改，清单跟着变。

![证据清单](docs/images/08-evidence.png)

### 6. 文书生成与在线预览

「生成文书」页勾选需要的产物类型，一次生成。截图演示案件一次出了 26 个文件：起诉状与答辩状事实部分、证据目录与母表、案件大事记（正文与简表 docx / 母表 xlsx）、时间轴图与溯源索引、关系图、统计图、庭审对抗图、课件 PPT 和案件看板。

![生成文书与版本列表](docs/images/09-build.png)

每个构建版本独立目录保存（外加一份 `manifest.json`），文件名可点「预览」在网页里直接看内容，也可以下载单份原文件或整包 zip。下面是生成的《民事起诉状-事实部分.docx》预览：事实分条列出，每条后面挂 `[原证x·出处位置]`，没有编号的标 `［待补出处］`；当事人、法院和落款处留白待填。

![起诉状事实部分在线预览](docs/images/10-preview-complaint.png)

《证据目录.docx》同样可以直接预览。证明对象已经按事实填好，来源、形式、页数、册内页码等需要核对原件后才能确定的栏位留白，由律师填。

![证据目录在线预览](docs/images/11-preview-evidence.png)

### 7. 诉讼可视化：交互式看板与分泳道时间线

「案件看板」是一个独立 HTML 文件，内嵌在第六步页面里，也可以新窗口打开或拷给同事用。点击任意事实卡片可查看原文出处，不需要后端服务。

时间线页签支持四种视图切换：单一时间轴、按事件类型分泳道、按材料分泳道、按当事人分泳道。下图是按当事人分泳道后的效果——每个主体各占一列（图中可见 `xx臻品第三届业委会`、`某丙`、`某丁` 等主体泳道以及「（未标主体）」列，原告 `xx` 等其余主体列可向右横向滚动查看），每列内按日期排列该主体的事件卡片，各方分别做了什么，横向一对照就清楚。

![按当事人分泳道的时间线](docs/images/12-swimlane.png)

看板还有对照矩阵、证据索引、疑似重复核对（先用向量找相似事实对，再用模型逐对判断是否同一事实）和人工待审裁决。统计页签展示事件类型分布、证据编号覆盖率、各主体涉及事实数，以及抽取时模型标注的不确定事项，用来找证据链缺口。

![统计与证据缺口](docs/images/16-board-stats.png)

### 8. 诉讼可视化：时间轴摘要与重画

除了看板里的交互视图，还会同时生成可以直接插进文档或演示的静态时间轴图（SVG / PNG / PPTX / VSDX / drawio）。

**时间轴摘要图**按关键事实优先、时间均匀分布抽取节点，双栏排布，避免一页塞不下全部事件（样例 126 项事实选取 24 个节点）；放不下的其余事实全部列在配套的《时间轴-溯源索引.docx》附录里，不漏项。

![时间轴摘要图](docs/images/13-timeline-summary.png)

**时间轴重画**提供三种风格（在「生成文书」页选择）：

- **白描**：纯黑白线稿，不依赖色彩表达重点，适合打印随卷提交或黑白复印；
- **墨红**：灰底卡片，仅一处深红标出最关键事件；
- **简蓝**：蓝调点阵风格，适合内部汇报和讲课。

下面左边是白描，右边是墨红（均直接取构建产物原图）。图上文字只来自底稿事实的事项，不做改写；重画取按日期排序前 20 项事实绘制，深红仅标一处重点事件，完整清单同样可在《时间轴-溯源索引.docx》核对。

<p>
  <img src="docs/images/14-redraw-mono.png" alt="白描风格时间轴重画" width="49%">
  <img src="docs/images/15-redraw-mohong.png" alt="墨红风格时间轴重画" width="49%">
</p>

## 命令行与可复现构建

Web 工作台之外，仓库也带一个命令行工具 `bin/lawdoc`，把同一套固定模板包装成构建目录：

```bash
bin/lawdoc init cases/某案                  # 建案件目录（lawdoc.yaml + 示例 casefile.json）
bin/lawdoc build cases/某案                 # 全量构建
bin/lawdoc build cases/某案 --templates evidence,complaint   # 只出指定模板
bin/lawdoc verify cases/某案/build/某案-<digest>              # 校验产物哈希与 manifest
```

`lawdoc.yaml` 示例：

```yaml
name: demo-case
epoch: 2026-01-01T00:00:00Z     # 固定构建时间（SOURCE_DATE_EPOCH）
formats: word,excel,brief
templates: chronicle,evidence,complaint,timeline,board
```

前置说明：CLI 不依赖大模型接口，激活上面的 `.venv` 即可运行。`chronicle` 的 Word 交付版由上游脚本调用 Node.js 渲染，还需要 `docx` npm 包：若要 Word 大事记，请先安装 Node.js 并在仓库根目录执行 `npm install --no-save docx`；不装会自动改出同内容的 `案件大事记.md`（其余产物照常），`bin/lawdoc build` 的 JSON 报告 `warnings` 也会写明原因。

| template | 主要产物 | 输入 |
| --- | --- | --- |
| `chronicle` | 案件大事记 Word docx（需 Node.js + npm docx，缺则自动改出同名 md）/ 母表 xlsx / 简表 SVG | `casefile.json` |
| `evidence` | 证据目录 docx / 母表 xlsx | `evidence.json`（可选，缺则从 facts 派生） |
| `complaint` | 起诉状事实部分 docx（带证据锚点） | `casefile.json` |
| `timeline` | 时间轴 svg | `casefile.json` |
| `board` | 案件看板 html / 数据 json | `casefile.json` |

可复现靠三件事做到：

1. 固定 `TZ=UTC`、`PYTHONHASHSEED=0` 和 `lawdoc.yaml` 里的 `epoch`；docx / xlsx 的 ZIP 条目排序、时间戳和 `docProps/core.xml` 里的创建修改时间统一归一化，正文 XML 不动（见 `tools/ooxml_normalize.py`）。
2. digest 取输入哈希、输出哈希、工具链版本、模板列表和 epoch 的规范化 JSON 的 sha256；同一输入在同一工具链下连跑两次 digest 一致，换 digest 就说明内容有变化。
3. 构建结束输出「待确认清单」并写进 `build-report.json`：证据目录缺页数声明、起诉状残留空白处、缺证据编号的事实都会列出来提醒，不静默放过。

## 自托管部署

### 方式一：Docker Compose（推荐）

代码里自带的 `studio/docker-compose.yml` 把服务映射在宿主机 `127.0.0.1:3120`：

```bash
cd studio

# 按需写一份 studio/.env（compose 从这里读变量替换）：
cat > .env <<'EOF'
# 纯自托管可设 0，避免扫描件 OCR 按页扣本地算力（BYOK 调用本身始终不扣算力）
LAWDOC_OCR_PRICE=0
# 公开部署时设为 0 可关闭自助注册（默认 1 开放注册，首个注册的账号为管理员）
LAWDOC_ALLOW_REGISTER=1
EOF

docker compose up -d --build
```

打开 `http://127.0.0.1:3120`，默认显示**账号密码**登录/注册页，第一个注册的账号自动成为管理员。

**大模型完全由你自己设置**：仓库默认不预置任何外部模型网关（`LAWDOC_MODEL_BASE_URL` 默认留空、不往数据库里塞模型，外部扫码登录/计费集成也默认关闭）。登录后点右上角 **「模型设置」**，填入任意 OpenAI 兼容接口（DeepSeek、OpenAI、通义、本地 Ollama / vLLM / MLX 等）的接口地址、API Key 和模型名即可开始抽取与分析；BYOK 调用走你自己的额度，不扣站内算力。向量默认用本地内置的中文向量模型，也可在「模型设置」里改成你自己的远程向量接口。

自托管提示：

- 如果部署者希望给全站预置一组公共模型供下拉选择，才需要额外设 `LAWDOC_MODEL_BASE_URL` / `LAWDOC_MODEL_API_KEY`；不设就只用「模型设置」里的个人模型。
- 模型接口跑在宿主机本机（如 Ollama）时：本机 Python 运行填 `http://127.0.0.1:11434/v1`；Docker 运行填 `http://host.docker.internal:11434/v1`（compose 已配 `host-gateway`，Linux/macOS/Windows 均可解析到宿主机）。两种情况都把 `LAWDOC_MODEL_ALLOW_LOCAL=1` 加到对应的 `.env`（默认拦截回环/宿主机网关地址以防 SSRF）；指向局域网地址默认放行。
- 数据全部落在 `studio/data`（SQLite 数据库、各案材料与构建产物；Docker 内为 `/data`），备份这一个目录即可。

### 方式二：本机 Python 运行

需要 Python **3.11 及以上**（本仓库测试用 3.14 跑通）。注意 macOS 系统自带 `/usr/bin/python3` 常是 **3.9**，先跑 `python3 --version` 确认 ≥ 3.11；不足则先 `brew install python@3.12`，再用 `python3.12 -m venv .venv`。扫描件默认用随包自带的 RapidOCR 模型做本地识别（首次加载引擎约需几秒到十几秒），扫描 PDF 转图默认走 PyMuPDF；只有设了 `LAWDOC_DISABLE_PYMUPDF=1` 时才需要外部 `pdftoppm`（poppler，`brew install poppler`）。纯自用 BYOK 建议在 `.env` 设 `LAWDOC_OCR_PRICE=0`，避免图片 OCR 消耗注册赠送的本地算力。

> **注意 `.env` 加载方式**：Docker Compose 会自动读取根目录 `.env`；**本机 Python 运行不会自动读 `.env`**，必须按下面命令先把 `.env` 里的变量导入当前 shell，否则里面写的 `LAWDOC_OCR_PRICE`、`LAWDOC_MODEL_ALLOW_LOCAL` 等不会生效。

```bash
[ -f .env ] || cp .env.example .env
set -a; . ./.env; set +a
python3 -m venv .venv
source .venv/bin/activate
pip install -r studio/requirements.txt
uvicorn main:app --app-dir studio --host 127.0.0.1 --port 3120
```

### 常用环境变量

完整示例见根目录 `.env.example`（`.env` 已加入 `.gitignore` 和 `.dockerignore`，不会进版本库或镜像层）。

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `LAWDOC_STUDIO_DATA` | 本机 `studio/data`，容器内 `/data` | 数据目录：SQLite、材料、底稿与产物 |
| `LAWDOC_MODEL_BASE_URL` / `LAWDOC_MODEL_API_KEY` | 空 | 可选：为全站预置公共模型表；默认留空则不预置任何外部模型，只用用户自己设置的模型 |
| `LAWDOC_ALLOW_REGISTER` | `1` | 设为 `0` 关闭自助注册（已注册用户仍可正常登录） |
| `LAWDOC_EASYAI_API` | 空 | 可选：外部网关登录/计费集成；默认留空即关闭，登录页只显示账号密码 |
| `LAWDOC_MODEL_ALLOW_LOCAL` | `0` | 设为 `1` 才允许 BYOK 接口指向 `127.0.0.1` / `localhost`（本机跑 Ollama / vLLM 时打开） |
| `LAWDOC_MODEL_ALLOW_PRIVATE` | `1` | 是否允许指向内网私有地址（`192.168.x` / `10.x` 等） |
| `LAWDOC_OCR_PRICE` | `1` | OCR 每页扣费算力单价；自托管设 `0` |
| `LAWDOC_DISABLE_PYMUPDF` | `0` | 设为 `1` 禁用 PyMuPDF，扫描件改走外部 `pdftoppm`（闭源商业许可部署注意项） |
| `LAWDOC_EMBED_MODE` | `local` | 全局默认向量模式 `local` 或 `remote`，用户可在设置里覆盖 |
| `LAWDOC_LLM_TIMEOUT` / `LAWDOC_LLM_RETRIES` | `900` / `1` | 大模型单次读超时（秒）与超时重试次数 |
| `LAWDOC_MAX_TOKENS` / `LAWDOC_CHUNK_CHARS` | `16000` / `5000` | 单次抽取最大输出 token 与单块材料字数；本地小模型输出容易被截断时可把 chunk 调小（如 `2500`） |

## 目录结构

```text
studio/                    Web 工作台后端与前端（FastAPI 单页应用）
  vendor/                  运行时直接调用的重画与时间轴脚本
  docgen.py                按案件类型划分的固定文书模板
  clause_diff.py           确定性条款精确比对、关键参数比对与单份关键数字清单
  usercfg.py               用户自带模型 / 向量配置与安全校验
  vectors.py / embed.py    本地或远程向量计算与按标签隔离存储
bin/lawdoc                 命令行入口（version / init / build / verify）
tools/                     CLI 固定模板生成器与 OOXML 归一化
upstream/                  构建与来源核对用到的第三方源码（MIT），已剔除不影响运行的宣传配图
tests/                     本地与端到端回归测试
docs/                      许可说明、存储说明与本 README 的截图
NOTICE / PROVENANCE.md     第三方代码版权声明与来源台账
```

## 测试

测试使用本地假模型（`LAWDOC_LLM_MOCK`）或本地模拟服务运行，不消耗真实模型额度；用到的案件夹具全部是仓库自带的纯虚构数据（`tests/fixtures/sample_case/`），不依赖任何外部目录：

```bash
python tests/byok_local.py          # BYOK 配置、密钥掩码、SSRF 校验、优先级与向量隔离
python tests/security_local.py      # 默认不预置模型、未登录拦截、产物下载属主隔离、关闭注册开关
python tests/chat_edit_local.py     # 底稿 AI 修订链路
python tests/extract_guards.py      # 抽取截断保护与重试
python tests/theme_anchor.py        # 前端样式与锚点检查
python tests/local_auth_mock.py     # 本地注册登录与算力计费/权限边界
python tests/mock_studio_regression.py  # 全链路 mock 回归
python tests/preview_local.py       # 产物在线预览（docx/xlsx/pptx/svg/png/html/json）
python tests/new_features_local.py  # 全套文书生成、统计图、重画三风格、裁决落库
python tests/vectors_local.py       # 本地向量检索与定位
python tests/clause_diff_local.py   # 条款精确比对、数字防合并护栏、关键数字清单与接口
node tests/byok_ui_local.js         # 无头 Chrome BYOK 界面端到端检查（需 Node 与本机 Chrome/Chromium）
node tests/clause_diff_ui_local.js  # 无头 Chrome 条款精确比对 / 关键数字清单界面端到端检查
```

更多说明见 `tests/README.md`。

## 许可证、商标与贡献

本项目自有代码采用**双许可**：

- **AGPL-3.0**（见 `LICENSE`）：个人学习、研究、内部使用以及遵守 AGPL 义务的开源使用均免费。修改后通过网络向他人提供服务的，需按 AGPL 第 13 条向这些用户提供对应源代码。
- **商业许可**（见 `COMMERCIAL_LICENSE.md`）：需要闭源集成、闭源二次分发，或在不公开自身源代码的前提下对外提供 SaaS 服务，请购买单独商业许可。联系邮箱：`youyijia@agentmail.to`。

第三方组件：仓库中包含若干 MIT 许可的第三方排版与校验脚本（见 `NOTICE`、`PROVENANCE.md` 及 `upstream/`、`studio/vendor/` 下的 `LICENSE`），其原始版权声明依 MIT 条款保留。默认本地向量模型为 `bge-small-zh`（BAAI，MIT）。

**商标**：「lawdoc」「法墨」名称与标识不随代码许可授权用于商业推广，fork 分发请改名。
**贡献**：提交 Pull Request 即视为同意 `CLA.md`（允许项目以 AGPL 与商业双许可形式分发贡献）。完整说明见 `docs/licensing.md`。
