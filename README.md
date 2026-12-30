# LawDoc · Legal Document Workbench

**Litigation visualization workbench**

[English](README.md) | [简体中文](README.zh-CN.md)

Turn case materials into a structured fact dossier with traceable sources, then generate pleadings, evidence lists, case chronologies, timelines, and an interactive case board using fixed templates. Supports six procedure types: civil litigation, administrative litigation, administrative reconsideration, arbitration, labor arbitration, and enforcement. Every user can plug in their own LLM and embedding endpoints (BYOK, Bring Your Own Key), or run entirely offline and self-hosted without any external platform.

![LawDoc workbench home](docs/images/01-home.png)

> All screenshots in this README come from an actually running local instance of LawDoc and its real build outputs. The sample case is a civil complaint in a homeowners' committee decision-revocation dispute, **anonymized before import**: plaintiff masked as `xx`, defendant as `xx臻品第三届业委会` (anonymized third session of a homeowners' committee), other natural persons referred to as `某甲`–`某辛` (Person A–H style aliases), exact dates generalized to ten-day periods, and case numbers, national ID numbers, addresses, and bank account numbers removed. All dossier entries and all 26 build artifacts were scanned for sensitive data with zero residual hits. UI screenshots show the workbench's native Chinese interface, which generates Chinese legal documents.

## Workflow

The workbench is organized into six steps:

| Step | What it does |
| --- | --- |
| ① Materials | Upload txt / md / csv / xlsx / docx / pdf / html / images, or paste text directly; spreadsheets are converted row by row into text, and scans/images go through OCR; expand source text inline; **deterministic clause-level exact diff and key-number checklist** for contract review |
| ② Facts | Use the selected LLM to extract facts, parties, dates, amounts, and evidence citations; produces an editable, filterable fact dossier |
| ③ Issues · Relations | Run a second-pass model analysis over facts to refine claims, disputed issues (claim vs. defense), and legal relationships |
| ④ Evidence | Automatically group facts by evidence number into an evidence list: evidence name, facts to prove, and linked fact IDs |
| ⑤ Build documents | Generate docx / xlsx / svg / pptx / html outputs from fixed templates in one run; each version carries a digest and `manifest.json`, with online preview and zip download |
| ⑥ Case board | Standalone interactive HTML board with ten tabs: Facts, Timeline (with swimlanes), Timeline Chart, Matrix, Issues, Relations, Evidence, Possible Duplicates, Review Queue, and Statistics |

Two ground rules are baked into the build logic:

- **Verbatim citations, no conclusions invented for the lawyer.** Extracted facts carry evidence numbers and source locations, and the system verifies quoted passages by exact substring matching against source text; anything that fails is flagged as unverified. Party details, court name, signature blocks, page counts, and cross-examination conclusions are left blank in generated documents for the handling lawyer to fill in.
- **Numbers never merge away.** Fact deduplication, cross-chunk merging, and document pre-build deduplication compare full normalized content rather than a fixed character prefix (so a clause differing only in `30日` vs `90日` at the end is never swallowed). Duplicate-pair judgment and the merge endpoint enforce a hard numeric-parameter guard: conflicting terms/amounts/ratios/accounts/dates cannot be merged as duplicates.
- **Fixed templates, auditable versions.** Building again from the same dossier yields the same digest; editing any fact changes the digest, and `manifest.json` records input hashes, output hashes, and toolchain hashes for traceability.

## Feature Walkthrough (Live Screenshots)

### 1. Material Import and Source Viewing

Drop multiple files at once or paste text directly. After upload, each material shows its character count. Clicking "原文" (Source) expands the full text in place without downloading.

![Material import and source viewing](docs/images/02-materials.png)

**Clause-level exact comparison and key-number checklist (in tab ① Materials, bottom card).** LLMs and vector similarity treat "pay within 30 days" and "pay within 90 days" as nearly identical, which makes them unreliable as the sole check in contract review. Tab ① therefore includes a pure-Python, deterministic comparison engine (`studio/clause_diff.py`, zero LLM calls and zero platform credits):

- **Two-version exact diff:** select two uploaded materials or paste text into "基准版本" and "对照版本", then click "两版精确比对". Clauses are aligned by article number first and then ordered similarity; character-level diff ignores whitespace/line-wraps only (every other character, including punctuation and digits, is compared verbatim, with `autojunk=False`). An internal self-check verifies that stripping highlight tags reconstructs each original clause character-for-character.
- **Pinned parameter-change table:** term durations (days, workdays, months, years), monetary amounts, ratios/rates, specific dates, and long IDs/bank accounts are compared by normalized value (Chinese and Arabic numerals normalize identically: `三十日` = `30日`, `四万五千元` = `45,000元` — equivalent wording changes do not trigger false numeric alarms). All numeric changes plus any wording change in payment/settlement clauses are pinned at the top in red with `<del>` / `<ins>` highlights below.
- **Single-contract key-number checklist:** without a prior version to compare against, "生成单份关键数字清单" lists every clause containing durations, amounts, ratios, or payment terms verbatim alongside the exact parameter substrings for manual review. "下载 HTML 报告" exports a printable standalone report via `POST /api/cases/{cid}/clause-diff/html`; JSON is available from `POST /api/cases/{cid}/clause-diff` (`mode: "diff"` or `"register"`).

### 2. Bring Your Own Model and Embeddings (BYOK)

Open **Model Settings** ("模型设置") in the top-right corner and enter an OpenAI-compatible base URL, API key, and model name (DeepSeek, Qwen, OpenAI, SiliconFlow, self-hosted vLLM / Ollama / MLX, etc.). For embeddings, choose the built-in local `bge-small-zh` model (runs offline on CPU, no API key needed) or point to your own remote `/v1/embeddings` endpoint.

![Model and embedding settings (BYOK)](docs/images/03-byok.png)

- **Keys are stored only in server-side SQLite.** The frontend only receives a masked preview, and submitting the mask back never overwrites the saved key.
- Selecting **"My LLM"** routes extraction, issue analysis, AI revision, and duplicate-pair judgment through your own endpoint, **consuming zero platform credits**. To use a model on your own machine, point the URL to its OpenAI-compatible endpoint.
- **SSRF protection:** endpoint URLs must use http/https and contain no embedded credentials. Loopback (`127.0.0.1`, `localhost`) and link-local/cloud metadata addresses (`169.254.x.x`) are blocked by default, and resolved IPs are re-checked before every request. Private LAN addresses are allowed by default. Set `LAWDOC_MODEL_ALLOW_LOCAL=1` if you need to reach `localhost` or `host.docker.internal`.
- **Automatic re-embedding on model change:** switching the embedding endpoint or model automatically recomputes vectors for all of that user's cases in the background. Vectors are stored per model tag, so different models never get mixed.

### 3. Fact Dossier and Source Verification

Choose a model at the top of the Facts tab to run extraction. Each fact is one row showing: ID, key-fact flag, date (with date precision: day / month / year / range), subject, verbatim content, involved parties, evidence number, and clause location. Filter by keyword, party, or event type, or toggle "key facts only". Every fact can be added, edited, or deleted; click "保存底稿" (Save Dossier) to persist.

![Fact dossier table](docs/images/04-facts.png)

Click **出处 (Source)** on any row to expand the corresponding source text card below. The header shows the fact ID, subject, material ID, and location (for example `F004 · ... · Source M01 Part 1, Group 1`), and highlights the exact matching passage in the source text in yellow so you can verify citations word for word.

![Fact source verification](docs/images/05-fact-source.png)

### 4. Claims and Disputed Issues

The **Issues · Relations** tab sends existing facts to the model for a second-pass analysis to complete claims, disputed issues, and legal relationships, all editable before saving. The screenshot below shows a real inference result on our anonymized sample dossier: LawDoc scopes claim filtering to the complaint's **"Litigation Claims" (诉讼请求)** section, keeping its exact **8 claims** while filtering out non-claim sentences from the facts-and-reasoning narrative (with `xx` as the claimant); analysis identifies **5 disputed issues**, matching the five groups of challenged committee decisions one-to-one, and consolidates **4 legal relationships**.

![AI extraction and litigation claims](docs/images/06-claims.png)

In the generated board, the **Issues** tab organizes each issue into a card: required elements, claim, opposing defense, issues to prove / review focus, and linked fact IDs (e.g., `F004`–`F022`). Our sample has only a unilateral complaint and no defense filing yet, so the defense field honestly displays `—`, highlighting exactly where pre-trial preparation for likely defenses is still needed.

![Issues board](docs/images/07-board-issues.png)

### 5. Automatic Evidence Grouping

No manual copying of facts into spreadsheets. The **Evidence** tab groups facts by evidence number: which fact IDs belong to each number, what fact is to be proved (verbatim subject), and document status. The evidence name comes from the source material name (in this sample all facts came from a single complaint, so the name column consistently shows that material name). Out of 126 facts, 94 carry an evidence number, grouping into 57 distinct evidence numbers. Edit evidence numbers or facts on the Facts tab and the list updates automatically.

![Evidence list](docs/images/08-evidence.png)

### 6. Document Generation and Online Preview

On the **Build** tab, select which artifact types you want and generate them in one run. Our sample build produced 26 files: fact sections of complaint and statement of defense, evidence list and master sheet, case chronicle (docx body and summary plus xlsx master), timeline chart and traceability index, legal relations graph, statistics chart, adversarial matrix, presentation deck, and interactive case board.

![Document generation and version list](docs/images/09-build.png)

Each build version is stored in its own directory along with `manifest.json`. Click a filename to preview it in the browser, download an individual original file, or download everything as a zip. Below is the generated `民事起诉状-事实部分.docx` (Fact Section of Civil Complaint) preview: facts are listed chronologically with `[evidence · source]` anchors, and items without a number are marked pending citation; party names, court name, and signature blocks are left blank for the lawyer to complete.

![Online preview of complaint fact section](docs/images/10-preview-complaint.png)

`证据目录.docx` (Evidence List) can be previewed the same way. The facts-to-prove column is already filled from dossier facts, while source, form, page count, and bundle page numbers—which must be checked against physical exhibits—are left blank for the lawyer.

![Online preview of evidence list](docs/images/11-preview-evidence.png)

### 7. Litigation Visualization: Interactive Board and Party Swimlanes

The **Case Board** is a standalone HTML file embedded in step ⑥, which can also be opened in a new window or sent directly to colleagues. Clicking any fact card shows its source citation without needing a backend server.

The Timeline tab offers four views: single timeline, swimlanes by event type, swimlanes by material, and swimlanes by party. The screenshot below uses **party swimlanes**: each party gets its own column (you can see columns for `xx臻品第三届业委会`, `某丙`, `某丁`, and an "(unassigned party)" lane; lanes for the plaintiff `xx` and others extend further right via horizontal scrolling). Event cards in each column are ordered by date, making side-by-side comparison of what each party did straightforward.

![Timeline grouped by party swimlanes](docs/images/12-swimlane.png)

The board also includes a matrix view, evidence index, possible-duplicate review (first finds similar fact pairs with embeddings, then asks the model whether each pair is the same fact), and a manual review queue. The Statistics tab shows event-type distribution, evidence-number coverage, fact counts per party, and uncertainties flagged by the model during extraction to help spot gaps in the chain of evidence.

![Statistics and evidence gaps](docs/images/16-board-stats.png)

### 8. Litigation Visualization: Timeline Summary and Redrawn Timeline

Alongside interactive views in the board, LawDoc generates static timeline charts (SVG / PNG / PPTX / VSDX / drawio) ready to drop into documents or slides.

The **Timeline Summary** picks nodes prioritizing key facts and spacing them evenly over time, arranged in two columns to fit on one page (the sample's 126 facts are condensed into 24 nodes); all remaining facts are listed in full in the appendix of the companion `时间轴-溯源索引.docx` (Traceability Index) so nothing is dropped.

![Timeline summary chart](docs/images/13-timeline-summary.png)

**Timeline Redraw** offers three styles (selected on the Build tab):

- **Mono (白描):** pure black-and-white line drawing that does not rely on color to convey emphasis—ideal for filing with court bundles or photocopying;
- **Ink & Red (墨红):** gray cards with a single deep-red accent marking one key event;
- **Clean Blue (简蓝):** blue-toned dot-grid style suited to internal briefings and presentations.

Left: Mono. Right: Ink & Red (both are unmodified build outputs). Text on the chart comes verbatim from fact subjects without rewriting; the redraw takes the first 20 date-ordered facts, marks a single deep-red highlight, and the complete fact list is always available in the companion Traceability Index docx.

<p>
  <img src="docs/images/14-redraw-mono.png" alt="Mono style timeline redraw" width="49%">
  <img src="docs/images/15-redraw-mohong.png" alt="Ink and red style timeline redraw" width="49%">
</p>

## CLI and Reproducible Builds

Besides the web workbench, the repository ships a CLI (`bin/lawdoc`) wrapping the same fixed templates:

```bash
bin/lawdoc init cases/demo-case                      # Create case directory (lawdoc.yaml + sample casefile.json)
bin/lawdoc build cases/demo-case                     # Full build
bin/lawdoc build cases/demo-case --templates evidence,complaint   # Build selected templates only
bin/lawdoc verify cases/demo-case/build/demo-case-<digest>        # Verify artifact hashes and manifest
```

Sample `lawdoc.yaml`:

```yaml
name: demo-case
epoch: 2026-01-01T00:00:00Z     # Fixed build timestamp (SOURCE_DATE_EPOCH)
formats: word,excel,brief
templates: chronicle,evidence,complaint,timeline,board
```

Prerequisites: the CLI does not call any LLM API—activate `.venv` as described below and run it. The Word version of `chronicle` is rendered via Node.js by an upstream script and requires the `docx` npm package: to get the Word chronicle, install Node.js and run `npm install --no-save docx` in the repo root. Without it, LawDoc automatically produces an equivalent `案件大事记.md` instead (all other outputs still build normally), and the `warnings` field in `bin/lawdoc build`'s JSON report explains why.

| Template | Main outputs | Input |
| --- | --- | --- |
| `chronicle` | Case chronicle Word docx (needs Node.js + npm docx; falls back to `.md` otherwise) / master xlsx / summary SVG | `casefile.json` |
| `evidence` | Evidence list docx / master xlsx | `evidence.json` (optional; derived from facts if omitted) |
| `complaint` | Complaint fact-section docx (with evidence anchors) | `casefile.json` |
| `timeline` | Timeline svg | `casefile.json` |
| `board` | Interactive case board html / data json | `casefile.json` |

Reproducibility relies on three mechanisms:

1. Pinned `TZ=UTC`, `PYTHONHASHSEED=0`, and `epoch` in `lawdoc.yaml`; ZIP entry order, timestamps, and `docProps/core.xml` created/modified times inside docx/xlsx files are normalized without touching body XML (`tools/ooxml_normalize.py`).
2. The digest is the sha256 of canonical JSON covering input hashes, output hashes, toolchain versions, template list, and epoch. Two consecutive builds with identical input on the same toolchain produce the same digest; a different digest signals a content change.
3. Every build emits a "to-confirm checklist" into `build-report.json`: missing page-count declarations in the evidence list, remaining blanks in pleadings, and facts lacking evidence numbers are flagged instead of silently passed through.

## Self-Hosted Deployment

### Option 1: Docker Compose (Recommended)

The bundled `studio/docker-compose.yml` binds the service to `127.0.0.1:3120` on the host:

```bash
cd studio

# Optional: create studio/.env for compose variable substitution:
cat > .env <<'EOF'
# Set to 0 for pure self-hosting so scanned-page OCR does not consume local credits (BYOK itself never consumes credits)
LAWDOC_OCR_PRICE=0
# Set to 0 on public deployments to disable self-service registration (default 1; first registered user becomes admin)
LAWDOC_ALLOW_REGISTER=1
EOF

docker compose up -d --build
```

Open `http://127.0.0.1:3120`. You will see an **account & password** login/registration page; the first registered account automatically becomes administrator.

**Models are configured entirely by you.** The repository ships with no preset external model gateway by default (`LAWDOC_MODEL_BASE_URL` is empty, nothing is pre-seeded into the database model table, and external QR-login/billing integration is off). After logging in, click **Model Settings ("模型设置")** in the top-right corner and enter an OpenAI-compatible URL, API key, and model name (DeepSeek, OpenAI, Qwen, local Ollama / vLLM / MLX, etc.). BYOK calls use your own quota and cost no platform credits. Embeddings default to the built-in local Chinese embedding model, or can be switched to your own remote embedding endpoint in Model Settings.

Self-hosting notes:

- Only set `LAWDOC_MODEL_BASE_URL` / `LAWDOC_MODEL_API_KEY` if you, as the operator, want to pre-seed a shared model into the dropdown for all users. Leave them empty to rely solely on each user's personal model in Model Settings.
- **Connecting to a model running on the host machine (e.g., Ollama):** when running via local Python, use `http://127.0.0.1:11434/v1`; when running via Docker, use `http://host.docker.internal:11434/v1` (compose already configures `host-gateway`, resolving on Linux/macOS/Windows). In both cases add `LAWDOC_MODEL_ALLOW_LOCAL=1` to your `.env` (loopback/host-gateway addresses are blocked by default against SSRF). LAN addresses are allowed by default.
- **All data lives in `studio/data`** (SQLite database, case materials, and build outputs; `/data` inside Docker). Backing up that single directory backs up everything.

### Option 2: Local Python

Requires Python **3.11+** (tested on 3.14). Note that macOS's system `/usr/bin/python3` is often **3.9**—check `python3 --version` first. If below 3.11, run `brew install python@3.12` and then use `python3.12 -m venv .venv`. Scanned pages are OCR'd locally with bundled RapidOCR models by default (first engine load takes several seconds), and scanned PDFs are rasterized via PyMuPDF by default. You only need external `pdftoppm` (poppler, `brew install poppler`) if you set `LAWDOC_DISABLE_PYMUPDF=1`. For personal BYOK use, set `LAWDOC_OCR_PRICE=0` in `.env` so image OCR does not use up the registration starter credits.

> **Note on `.env` loading:** Docker Compose reads root `.env` automatically, whereas **local Python execution does not**. You must source `.env` into your shell as shown below, or variables like `LAWDOC_OCR_PRICE` and `LAWDOC_MODEL_ALLOW_LOCAL` will not take effect.

```bash
[ -f .env ] || cp .env.example .env
set -a; . ./.env; set +a
python3 -m venv .venv
source .venv/bin/activate
pip install -r studio/requirements.txt
uvicorn main:app --app-dir studio --host 127.0.0.1 --port 3120
```

### Common Environment Variables

See `.env.example` in the repository root for the full list (`.env` is in both `.gitignore` and `.dockerignore`, so it never enters git history or image layers).

| Variable | Default | Description |
| --- | --- | --- |
| `LAWDOC_STUDIO_DATA` | `studio/data` locally, `/data` in container | Data directory: SQLite, materials, dossiers, and build outputs |
| `LAWDOC_MODEL_BASE_URL` / `LAWDOC_MODEL_API_KEY` | Empty | Optional: pre-seed a shared site-wide model; leave empty to use only user-configured BYOK models |
| `LAWDOC_ALLOW_REGISTER` | `1` | Set to `0` to disable self-service registration (existing users can still log in) |
| `LAWDOC_EASYAI_API` | Empty | Optional: external gateway login/billing integration; disabled when empty, login page shows account/password only |
| `LAWDOC_MODEL_ALLOW_LOCAL` | `0` | Set to `1` to allow BYOK endpoints on `127.0.0.1` / `localhost` / `host.docker.internal` (enable when running Ollama/vLLM on your own machine) |
| `LAWDOC_MODEL_ALLOW_PRIVATE` | `1` | Whether to allow private LAN addresses (`192.168.x`, `10.x`, etc.) |
| `LAWDOC_OCR_PRICE` | `1` | Credits charged per OCR page; set `0` for self-hosting |
| `LAWDOC_DISABLE_PYMUPDF` | `0` | Set to `1` to disable PyMuPDF and rasterize scans with external `pdftoppm` (relevant for closed-source commercial deployments) |
| `LAWDOC_EMBED_MODE` | `local` | Global default embedding mode: `local` or `remote`; users can override in settings |
| `LAWDOC_LLM_TIMEOUT` / `LAWDOC_LLM_RETRIES` | `900` / `1` | Per-call LLM read timeout (seconds) and retry count on timeout |
| `LAWDOC_MAX_TOKENS` / `LAWDOC_CHUNK_CHARS` | `16000` / `5000` | Max output tokens per extraction call and chunk size in characters; lower chunk size (e.g., `2500`) if a small local model truncates output |

## Repository Layout

```text
studio/                    Web workbench backend and frontend (FastAPI single-page app)
  vendor/                  Redraw and timeline scripts invoked at runtime
  docgen.py                Fixed document templates by procedure type
  clause_diff.py           Deterministic clause exact diff, parameter comparison, and key-number checklist
  usercfg.py               User-supplied model / embedding config and security validation
  vectors.py / embed.py    Local or remote embedding computation and tag-isolated storage
bin/lawdoc                 CLI entry point (version / init / build / verify)
tools/                     CLI fixed-template generators and OOXML normalization
upstream/                  Third-party sources used in building and provenance checks (MIT)
tests/                     Local and end-to-end regression tests
docs/                      Licensing notes, storage notes, and README screenshots
NOTICE / PROVENANCE.md     Third-party copyright notices and provenance ledger
```

## Tests

Tests run against a local fake model (`LAWDOC_LLM_MOCK`) or local mock servers, consuming zero real model quota. Test fixtures (`tests/fixtures/sample_case/`) are fictional data bundled in the repository and require no external directories:

```bash
python tests/byok_local.py              # BYOK config, key masking, SSRF validation, precedence, vector isolation
python tests/security_local.py          # No default model pre-seeding, auth guards, owner-isolated downloads, signup toggle
python tests/chat_edit_local.py         # AI revision flow on dossier
python tests/extract_guards.py          # Truncation guards, retries, JSON recovery, and merge rules
python tests/theme_anchor.py            # Frontend style and anchor checks
python tests/local_auth_mock.py         # Local signup/login and credit/permission boundaries
python tests/mock_studio_regression.py  # Full-chain mock regression
python tests/preview_local.py           # Online artifact preview (docx/xlsx/pptx/svg/png/html/json)
python tests/new_features_local.py      # Document suite, stats chart, three redraw styles, review persistence
python tests/vectors_local.py           # Local vector search and location
python tests/clause_diff_local.py       # Exact clause diff, numeric non-merge guards, key-number checklist, APIs
node tests/byok_ui_local.js             # Headless Chrome BYOK UI end-to-end check (requires Node + local Chrome/Chromium)
node tests/clause_diff_ui_local.js      # Headless Chrome clause-diff / key-number checklist UI end-to-end check
```

See `tests/README.md` for more details.

## License, Trademark, and Contributing

The project's own code is **dual-licensed**:

- **AGPL-3.0** (see `LICENSE`): free for personal study, research, internal use, and open-source use under AGPL obligations. If you modify LawDoc and provide it as a network service to others, you must offer them the corresponding source code under AGPL Section 13.
- **Commercial license** (see `COMMERCIAL_LICENSE.md`): for closed-source integration, closed-source redistribution, or offering SaaS services without releasing your own source code, please purchase a separate commercial license. Contact: `youyijia@agentmail.to`.

**Third-party components:** the repository includes MIT-licensed layout and verification scripts (see `NOTICE`, `PROVENANCE.md`, and `LICENSE` files under `upstream/` and `studio/vendor/`). Their original copyright notices are retained per MIT terms. The default local embedding model is `bge-small-zh` (BAAI, MIT).

**Trademark:** the names and logos "LawDoc" and "法墨" are not licensed with the code for commercial promotion. Please rename your fork when redistributing.
**Contributing:** submitting a Pull Request signifies agreement to `CLA.md` (allowing the project to distribute contributions under both AGPL and commercial licenses). See `docs/licensing.md` for full details. Note that the generated legal documents are working drafts intended for review by a qualified legal professional, not legal advice.
