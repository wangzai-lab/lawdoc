# 测试说明

所有本地测试都不访问外部模型服务、不依赖真实案件材料，测试数据全部来自仓库自带的虚构夹具（`tests/fixtures/sample_case/`）。在项目根目录用虚拟环境的 Python 运行即可（建议 Python 3.11+）：

```bash
# 准备环境（首次）
python3 -m venv .venv
.venv/bin/pip install -r studio/requirements.txt pytest httpx

# 本地单测（进程内 TestClient，自动建临时数据库）
.venv/bin/python tests/byok_local.py               # 期望 BYOK ALL OK
.venv/bin/python tests/security_local.py           # 期望 SECURITY ALL OK
.venv/bin/python tests/chat_edit_local.py          # 期望 CHAT EDIT ALL OK
.venv/bin/python tests/extract_guards.py           # 期望 EXTRACT GUARDS OK
.venv/bin/python tests/theme_anchor.py             # 期望 THEME ANCHOR OK
.venv/bin/python tests/local_auth_mock.py          # 期望 LOCAL AUTH MOCK OK
.venv/bin/python tests/mock_studio_regression.py   # 期望 REGRESSION OK
.venv/bin/python tests/preview_local.py            # 期望 PREVIEW ALL OK
.venv/bin/python tests/new_features_local.py       # 期望 NEW FEATURES ALL OK
.venv/bin/python tests/vectors_local.py            # 期望 VECTORS ALL OK
.venv/bin/python tests/clause_diff_local.py        # 期望 CLAUSE DIFF ALL OK
```

## 起真实本地服务做界面/任务测试（用假模型）

```bash
mkdir -p /tmp/lawdoc-mock-data
LAWDOC_STUDIO_DATA=/tmp/lawdoc-mock-data \
LAWDOC_LLM_MOCK=1 \
LAWDOC_MOCK_DELAY=3 \
LAWDOC_MODEL_BASE_URL=http://mock.local/v1 \
LAWDOC_MODEL_API_KEY=test \
PYTHONPATH=studio .venv/bin/uvicorn main:app --host 127.0.0.1 --port 3123
```

另开一个终端：

```bash
LAWDOC_BASE=http://127.0.0.1:3123 .venv/bin/python tests/tasks_local.py   # 任务进度、步骤文字与取消
node tests/byok_ui_local.js                                            # 无头 Chrome BYOK 弹窗 E2E（脚本自起服务端口见文件头）
node tests/clause_diff_ui_local.js                                     # 无头 Chrome 条款精确比对与关键数字清单 E2E（脚本自起服务，无需先起 3123）
```

> 提示：测试里为了让 `LAWDOC_LLM_MOCK=1` 模式下能选中「系统模型表」里的模型，部分测试会显式给进程设置一个假地址 `LAWDOC_MODEL_BASE_URL=http://mock.local/v1` 触发模型种子写入；真实运行时默认留空，不会预置任何外部模型。
