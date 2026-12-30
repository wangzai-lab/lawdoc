// 条款精确比对 / 关键数字清单 UI 端到端（本地服务 + 无头 Chrome CDP，零外部测试库依赖）
// 跑法：node tests/clause_diff_ui_local.js   → 结尾输出 CLAUSE DIFF UI ALL OK
// 环境变量 PYTHON 可指定含项目依赖的 python 解释器；CHROME 可指定 Chrome/Chromium 路径。
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');

const ROOT = path.resolve(__dirname, '..');
const PORT = Number(process.env.CD_UI_PORT || 18651);
const CDP = Number(process.env.CD_UI_CDP_PORT || 19487);
const CHROME = process.env.CHROME || ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/google-chrome'].find(p => fs.existsSync(p)) || 'google-chrome';
const PYTHON = process.env.PYTHON || [path.join(ROOT, '.venv/bin/python'), path.join(ROOT, '.venv314/bin/python')].find(p => fs.existsSync(p)) || 'python3';
const DATA = fs.mkdtempSync(path.join(os.tmpdir(), 'lawdoc-cd-ui-'));
const PROFILE = fs.mkdtempSync(path.join(os.tmpdir(), 'lawdoc-cd-prof-'));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const fails = [];
function ok(name, cond, detail = '') {
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (detail ? '  ' + String(detail).slice(0, 140) : ''));
  if (!cond) fails.push(name);
}

const BASE_TXT = [
  '第一条 合同价款为人民币45,000元。',
  '第八条 付款方式：甲方应在收到乙方开具的合法有效增值税专用发票之日起30日内支付货款，收款账户为6222021234567890123。',
  '第九条 本合同为双方保密约定条款，任何一方不得向无关第三方泄露商业秘密，本条款持续有效。',
].join('\n');
const TARGET_TXT = BASE_TXT.replace('30日内', '90日内').replace('6222021234567890123', '6222021234567890999');

(async () => {
  const env = { ...process.env, LAWDOC_STUDIO_DATA: DATA, LAWDOC_LLM_MOCK: '1' };
  delete env.PYTHONPATH;
  const srv = spawn(PYTHON, ['-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', String(PORT)], {
    cwd: path.join(ROOT, 'studio'), env, stdio: 'ignore',
  });
  const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run', `--remote-debugging-port=${CDP}`,
    '--user-data-dir=' + PROFILE, '--window-size=1440,1000', 'about:blank'], { stdio: 'ignore' });
  let ws;
  try {
    let up = false;
    for (let i = 0; i < 60; i++) {
      try { const r = await fetch(`http://127.0.0.1:${PORT}/health`); if (r.ok) { up = true; break; } } catch (e) {}
      await sleep(200);
    }
    ok('本地服务启动', up);
    if (!up) throw new Error('server not up');

    let target;
    for (let i = 0; i < 40; i++) {
      try {
        const list = await (await fetch(`http://127.0.0.1:${CDP}/json/list`)).json();
        target = list.find(t => t.type === 'page');
        if (target) break;
      } catch (e) {}
      await sleep(200);
    }
    ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    let id = 0;
    const pending = new Map();
    const jsErrors = [];
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
      else if (m.method === 'Runtime.exceptionThrown') jsErrors.push(m.params);
    };
    const send = (method, params = {}) => new Promise(res => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
    const evaljs = async expr => {
      const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
      if (r.result && r.result.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
      return r.result && r.result.result ? r.result.result.value : undefined;
    };
    await send('Page.enable');
    await send('Runtime.enable');
    await send('Page.navigate', { url: `http://127.0.0.1:${PORT}/` });
    await sleep(1500);

    const cid = await evaljs(`(async () => {
      const r = await fetch('/api/auth/register', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({username:'cd_ui_user', password:'pass123456'})});
      const j = await r.json();
      localStorage.setItem('ld_token', j.token);
      const H = {Authorization:'Bearer '+j.token, 'Content-Type':'application/json'};
      const rc = await fetch('/api/cases', {method:'POST', headers:H, body: JSON.stringify({title:'条款精确比对 UI 测试', domain:'civil'})});
      const caseId = (await rc.json()).id;
      for (const [name, text] of [['原合同', ${JSON.stringify(BASE_TXT)}], ['回传合同', ${JSON.stringify(TARGET_TXT)}]]) {
        const fd = new FormData(); fd.append('name', name); fd.append('text', text);
        await fetch('/api/cases/'+caseId+'/materials', {method:'POST', headers:{Authorization:'Bearer '+j.token}, body: fd});
      }
      return caseId;
    })()`);
    await send('Page.navigate', { url: `http://127.0.0.1:${PORT}/` });
    await sleep(1500);
    await evaljs(`openCase(${cid})`);
    await sleep(900);

    await evaljs(`(() => {
      const opts = document.querySelectorAll('#cdBaseSel option');
      if (opts.length >= 3) { $('cdBaseSel').value = opts[1].value; $('cdTargetSel').value = opts[2].value; }
      runClauseDiff('diff');
    })()`);
    await sleep(1000);
    const d = await evaljs(`(() => {
      const txt = $('cdResult').innerText;
      return {
        okMsg: $('cdStatus').innerText.includes('调用大模型 0 次'),
        has30: txt.includes('30日'), has90: txt.includes('90日'),
        hasAccOld: txt.includes('6222021234567890123'), hasAccNew: txt.includes('6222021234567890999'),
        topBox: txt.includes('关键数值 / 日期变动一览'),
        dels: document.querySelectorAll('#cdResult del.cd-del').length,
        ins: document.querySelectorAll('#cdResult ins.cd-ins').length,
      };
    })()`);
    ok('两版精确比对在页面跑通（0 模型调用提示）', d.okMsg);
    ok('30日→90日 在页面结果中检出', d.has30 && d.has90);
    ok('收款账号新旧号码均显示', d.hasAccOld && d.hasAccNew);
    ok('关键数值置顶表渲染且有 del/ins 高亮标签', d.topBox && d.dels > 0 && d.ins > 0);

    await evaljs(`runClauseDiff('register')`);
    await sleep(900);
    const reg = await evaljs(`(() => { const t = $('cdResult').innerText; return t.includes('30日') && t.includes('45,000元') && t.includes('条款原文（照录）'); })()`);
    ok('单份关键数字清单在页面跑通', reg === true);
    ok('全程无未捕获 JS 异常', jsErrors.length === 0, jsErrors.length);
  } finally {
    try { if (ws) ws.close(); } catch (e) {}
    try { chrome.kill('SIGKILL'); } catch (e) {}
    try { srv.kill('SIGTERM'); } catch (e) {}
    await sleep(500);
    try { fs.rmSync(DATA, { recursive: true, force: true }); } catch (e) {}
    try { fs.rmSync(PROFILE, { recursive: true, force: true }); } catch (e) {}
  }
  if (fails.length) { console.error('CLAUSE DIFF UI FAILED:', fails); process.exit(1); }
  console.log('CLAUSE DIFF UI ALL OK');
})().catch(e => { console.error(e); process.exit(1); });
