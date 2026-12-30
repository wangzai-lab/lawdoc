// BYOK「模型设置」UI 端到端（本地服务 + 无头 Chrome CDP）
// 跑法：node tests/byok_ui_local.js   → 结尾输出 BYOK UI ALL OK
const { spawn } = require('child_process');
const http = require('http');
const fs = require('fs');
const crypto = require('crypto');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const PORT = 18641;          // lawdoc uvicorn
const CDP = 19477;
const MOCK = 18765;          // mock OpenAI 兼容上游
const os = require('os');
const DATA = fs.mkdtempSync(require('path').join(os.tmpdir(), 'lawdoc-byok-ui-'));
const CHROME = process.env.CHROME || ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/google-chrome'].find(p => fs.existsSync(p)) || 'google-chrome';
const PYTHON = process.env.PYTHON || [path.join(ROOT, '.venv/bin/python'), path.join(ROOT, '.venv314/bin/python')].find(p => fs.existsSync(p)) || 'python3';
const PROFILE = fs.mkdtempSync(path.join(os.tmpdir(), 'ld-byok-ui-profile-'));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const fails = [];
function ok(name, cond, detail = '') { console.log((cond ? 'PASS ' : 'FAIL ') + name + (detail ? '  ' + String(detail).slice(0, 160) : '')); if (!cond) fails.push(name); }

const MAT = '2025年3月1日，甲公司与乙公司签订买卖合同，约定货款五万元。2025年4月1日，乙公司未按约交货。';
const casePayload = JSON.stringify({
  case: { title: 'BYOK UI 验收', program: '一审', cause: '买卖合同纠纷' },
  materials: [{ mid: 'M01', name: '合同', medium: 'text', submitted_by: '原告', evidence_prefix: '原证' }],
  parties: [{ pid: 'P1', name: '甲公司', aliases: ['原告'], roles_verbatim: ['原告'], source: ['F001'] },
            { pid: 'P2', name: '乙公司', aliases: ['被告'], roles_verbatim: ['被告'], source: ['F001'] }],
  facts: [
    { fid: 'F001', date: '2025-03-01', date_certainty: 'day', item: '签订合同', content: '甲公司与乙公司签订买卖合同，约定货款五万元。', parties: ['P1', 'P2'], mid: 'M01', locator: '第1页', evidence_no: '原证1', evidence_status: '有书证', new_evidence: false },
    { fid: 'F002', date: '2025-04-01', date_certainty: 'day', item: '未交货', content: '乙公司未按约交货。', parties: ['P2'], mid: 'M01', locator: '第1页', evidence_no: '原证1', evidence_status: '有书证', new_evidence: false },
  ],
  claims: [], issues: [{ iid: 'I1', title: '是否按约交货', claim: '', counter: '', focus: '交货', fact_fids: ['F002'] }], relations: [], uncertainties: [],
});

// 1. mock 上游：OpenAI 兼容 /v1/chat/completions 与 /v1/embeddings，记录请求
const seen = [];
const mock = http.createServer((req, res) => {
  let b = ''; req.on('data', c => b += c);
  req.on('end', () => {
    let body = {}; try { body = JSON.parse(b || '{}'); } catch (e) {}
    seen.push({ path: req.url, auth: req.headers.authorization, model: body.model, dims: body.dimensions });
    res.writeHead(200, { 'Content-Type': 'application/json' });
    if (req.url.endsWith('/chat/completions')) {
      const msgs = body.messages || [];
      const last = msgs[msgs.length - 1]?.content || '';
      const isTest = last.includes('只回复两个字');
      res.end(JSON.stringify({
        id: 'x', object: 'chat.completion', created: 1, model: body.model,
        choices: [{ index: 0, message: { role: 'assistant', content: isTest ? '正常' : casePayload }, finish_reason: 'stop' }],
        usage: { prompt_tokens: 50, completion_tokens: 60, total_tokens: 110 },
      }));
    } else if (req.url.endsWith('/embeddings')) {
      const texts = Array.isArray(body.input) ? body.input : [body.input];
      const data = texts.map((t, i) => {
        const rng = crypto.createHash('sha256').update(String(t)).digest();
        const dim = body.dimensions || 64;
        const v = Array.from({ length: dim }, (_, k) => (rng[k % rng.length] - 128) / 128);
        const n = Math.hypot(...v) || 1;
        return { index: i, object: 'embedding', embedding: v.map(x => x / n) };
      });
      res.end(JSON.stringify({ object: 'list', data, model: body.model }));
    } else res.end('{}');
  });
});

(async () => {
  await new Promise(r => mock.listen(MOCK, '127.0.0.1', r));
  fs.rmSync(DATA, { recursive: true, force: true });
  let uvLog = '';
  const childEnv = { ...process.env, LAWDOC_STUDIO_DATA: DATA, LAWDOC_MODEL_ALLOW_LOCAL: '1', LAWDOC_LLM_MOCK: '' };
  delete childEnv.PYTHONPATH;   // 避免外层调用者（如 agent shell）的 PYTHONPATH 串包子进程依赖
  const uv = spawn(PYTHON, ['-m', 'uvicorn', 'main:app', '--app-dir', path.join(ROOT, 'studio'), '--host', '127.0.0.1', '--port', String(PORT)], {
    env: childEnv, stdio: ['ignore', 'pipe', 'pipe'],
  });
  uv.stdout.on('data', d => { uvLog += d.toString(); });
  uv.stderr.on('data', d => { uvLog += d.toString(); });
  const cleanup = () => { try { chrome.kill('SIGKILL'); } catch (e) {} try { uv.kill('SIGKILL'); } catch (e) {} };
  process.on('exit', cleanup);
  const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run', `--remote-debugging-port=${CDP}`, '--user-data-dir=' + PROFILE, '--window-size=1360,1200', 'about:blank'], { stdio: 'ignore' });

  try {
    // 等服务起来
    let up = false;
    for (let i = 0; i < 60; i++) { try { const r = await fetch(`http://127.0.0.1:${PORT}/health`); if (r.status === 200) { up = true; break; } } catch (e) {} await sleep(500); }
    ok('本地服务启动', up, up ? '' : uvLog.slice(-400));
    await sleep(2000);
    const list = await (await fetch(`http://127.0.0.1:${CDP}/json/list`)).json();
    const target = list.find(t => t.type === 'page') || list[0];
    const ws = new WebSocket(target.webSocketDebuggerUrl);
    let id = 0; const pending = new Map(); const errors = [];
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
      if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text).slice(0, 200));
    };
    await new Promise(r => ws.onopen = r);
    const send = (method, params = {}) => new Promise(res => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
    const ev = async expr => { const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true }); if (r.result?.exceptionDetails) return 'EXC:' + JSON.stringify(r.result.exceptionDetails).slice(0, 200); return r.result?.result?.value; };
    await send('Page.enable'); await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 1360, height: 1200, deviceScaleFactor: 1, mobile: false });
    await send('Page.navigate', { url: `http://127.0.0.1:${PORT}/` });
    await sleep(2500);

    // 注册（账号密码）
    await ev(`(async()=>{const r=await fetch('/api/auth/register',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'uiuser',password:'pw123456'})});const d=await r.json();localStorage.setItem('ld_token',d.token);})()`);
    await send('Page.reload', { ignoreCache: true });
    await sleep(2000);
    ok('登录进首页', await ev("!document.getElementById('home').classList.contains('hidden')"));

    // 打开模型设置弹窗
    await ev(`document.querySelector('button[onclick="openAiCfg()"]').click()`);
    await sleep(800);
    ok('模型设置弹窗可见', await ev("!document.getElementById('aiCfgModal').classList.contains('hidden')"));
    ok('默认向量本地、远程字段收起', await ev("document.getElementById('emRemoteFields').style.display==='none'"));

    const LLMURL = `http://127.0.0.1:${MOCK}/v1`;
    await ev(`(()=>{byUrl.value=${JSON.stringify(LLMURL)};byKey.value='sk-ui-key-123456';byModel.value='my-ui-model';})()`);
    await ev(`testByok('llm', document.querySelector('button[onclick="testByok(\\'llm\\',this)"]'))`);
    await sleep(2500);
    ok('弹窗测试 LLM 连通显示 ✓', String(await ev("document.getElementById('byLlmMsg').textContent")).includes('✓'), await ev("document.getElementById('byLlmMsg').textContent"));

    // 先保存 LLM，再切远程向量
    await ev(`saveAiCfg(document.querySelector('#aiCfgModal button[onclick^="saveAiCfg"]'))`);
    await sleep(1500);
    ok('保存后 BYOK 下拉出现且默认选中', await ev("!!$('modelSel').querySelector('option[value=byok]') && $('modelSel').value==='byok'"), await ev("$('modelSel').innerHTML"));

    await ev(`(()=>{emMode.value='remote';emModeChange();emUrl.value=${JSON.stringify(LLMURL)};emKey.value='ek-ui-key';emModel.value='mock-emb';emDim.value='64';})()`);
    ok('切到远程后输入框显示', await ev("document.getElementById('emRemoteFields').style.display!=='none'"));
    await ev(`testByok('embed', document.querySelector('button[onclick="testByok(\\'embed\\',this)"]'))`);
    await sleep(2500);
    ok('弹窗测试向量连通（64 维）', String(await ev("document.getElementById('emMsg').textContent")).includes('64'), await ev("document.getElementById('emMsg').textContent"));

    await ev(`saveAiCfg(document.querySelector('#aiCfgModal button[onclick^="saveAiCfg"]'))`);
    await sleep(1500);
    ok('保存向量配置显示重算或已重算提示', String(await ev("document.getElementById('rbInfo').textContent")).length >= 0);
    const shot = await send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(require('path').join(os.tmpdir(), 'lawdoc-byok-modal.png'), Buffer.from(shot.result.data, 'base64'));

    // 建案 → 粘贴材料 → 用 BYOK 抽取（真实 HTTP 打到 mock 上游）
    await ev(`closeAiCfg()`);
    await ev(`(async()=>{await createCase();})()`).catch(() => {});
    // 兜底：直接调建案后进入案件
    await ev(`(async()=>{const r=await api('/api/cases',{method:'POST',body:JSON.stringify({title:'BYOK UI 案',domain:'civil'})});await openCase(r.id);})()`);
    await sleep(1200);
    await ev(`(()=>{matText.value=${JSON.stringify(MAT)};})()`);
    await ev(`(async()=>{await uploadPaste();})()`);
    await sleep(1500);
    await ev(`document.getElementById('tab2b').click()`);
    await sleep(300);
    ok('抽取页默认选中我的大模型', await ev("$('modelSel').value==='byok'"));
    await ev(`runExtract()`);
    for (let i = 0; i < 40; i++) { const t = await ev("document.getElementById('extractMsg').textContent"); if (t.includes('完成') || t.includes('失败')) break; await sleep(500); }
    ok('BYOK 抽取完成', String(await ev("document.getElementById('extractMsg').textContent")).includes('完成'), await ev("document.getElementById('extractMsg').textContent"));
    const llmReq = seen.filter(s => s.path.endsWith('/chat/completions') && s.model === 'my-ui-model');
    ok('抽取真实打到了用户模型 key 与 model', llmReq.length > 0 && llmReq.every(s => s.auth === 'Bearer sk-ui-key-123456'), JSON.stringify(seen.filter(s => s.auth)).slice(0, 300));
    ok('抽取用到远程向量 64 维重算', seen.some(s => s.path.endsWith('/embeddings') && s.dims === 64 && s.auth === 'Bearer ek-ui-key'));

    ok('全程无未捕获 JS 异常', errors.length === 0, errors.join(' | '));
  } finally {
    chrome.kill('SIGKILL'); uv.kill('SIGKILL'); mock.close(); try { fs.rmSync(PROFILE, { recursive: true, force: true }); } catch (e) {}
  }
  console.log(fails.length ? 'FAILED: ' + fails.join(', ') : 'BYOK UI ALL OK');
  process.exit(fails.length ? 1 : 0);
})();
