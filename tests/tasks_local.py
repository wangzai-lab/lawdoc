#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地 mock（LAWDOC_MOCK_DELAY=3）：验证 /api/cases/{cid}/tasks 进度、步骤文字、取消"""
import os, time, httpx
B = os.environ.get('LAWDOC_BASE', 'http://127.0.0.1:3123')
for _ in range(20):
    try:
        httpx.get(B + '/health', timeout=2); break
    except Exception: time.sleep(0.5)
c = httpx.Client(base_url=B, timeout=60)
u = c.post('/api/auth/register', json={'username': 'taskuser', 'password': 'pw123456'}).json()
if 'token' not in u:
    u = c.post('/api/auth/login', json={'username': 'taskuser', 'password': 'pw123456'}).json()
H = {'Authorization': 'Bearer ' + u['token']}
cid = c.post('/api/cases', headers=H, json={'title': '任务进度验收', 'domain': 'civil'}).json()['id']
c.post(f'/api/cases/{cid}/materials', headers=H, data={'name': '合同', 'text': '2025年3月1日甲公司与乙公司签订《买卖合同》，货款100000元。'})


def poll(tid, label):
    seen = []
    t0 = time.time()
    while time.time() - t0 < 60:
        s = c.get(f'/api/tasks/{tid}', headers=H).json()
        key = (s['pct'], s['step'])
        if not seen or seen[-1] != key:
            seen.append(key)
            print(f'  {label} {s["pct"]}% {s["step"]} (el {s["elapsed"]}s)')
        if s['status'] != 'running':
            return s, seen
        time.sleep(0.4)
    raise SystemExit('timeout')

# 1) extract 任务
r = c.post(f'/api/cases/{cid}/tasks', headers=H, json={'kind': 'extract', 'model_id': 1})
j = r.json(); print('create extract ->', r.status_code, j['status'], j['title'])
s, seen = poll(j['id'], 'extract')
print('  final:', s['status'], 'facts', (s.get('result') or {}).get('facts'), 'distinct steps', len(seen))
assert s['status'] == 'done' and s['result']['facts'] >= 1
assert len(seen) >= 3, '应该有多个进度点'

# 2) analyze 任务
j = c.post(f'/api/cases/{cid}/tasks', headers=H, json={'kind': 'analyze', 'model_id': 2}).json()
s, seen = poll(j['id'], 'analyze')
print('  final:', s['status'], 'issues', (s.get('result') or {}).get('issues'))
assert s['status'] == 'done'

# 3) build 任务：进度按件推进 + 中途停止
j = c.post(f'/api/cases/{cid}/tasks', headers=H, json={'kind': 'build'}).json()
time.sleep(0.25)
cs = c.post(f'/api/tasks/{j["id"]}/cancel', headers=H).json()
print('cancel ->', cs['status'], cs['step'])
s, seen = poll(j['id'], 'build-cancel')
print('  final:', s['status'], '| steps:', [x[1] for x in seen][:8])
assert s['status'] == 'cancelled'
nb = len(c.get(f'/api/cases/{cid}', headers=H).json()['builds'])
print('  builds after cancel:', nb)

# 4) build 完整任务
j = c.post(f'/api/cases/{cid}/tasks', headers=H, json={'kind': 'build', 'docs': ['evidence', 'timeline']}).json()
s, seen = poll(j['id'], 'build')
print('  final:', s['status'], 'files', len((s.get('result') or {}).get('files', [])), '| steps:', [x[1] for x in seen])
assert s['status'] == 'done' and len(s['result']['files']) >= 2

# 5) 错误路径：没材料的案子 extract → error 状态
cid2 = c.post('/api/cases', headers=H, json={'title': '空案', 'domain': 'civil'}).json()['id']
j = c.post(f'/api/cases/{cid2}/tasks', headers=H, json={'kind': 'extract', 'model_id': 1}).json()
s, _ = poll(j['id'], 'extract-empty')
print('  empty-case:', s['status'], s['error'])
assert s['status'] == 'error' and '材料' in (s['error'] or '')
print('TASKS ALL OK')
