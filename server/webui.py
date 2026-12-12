"""服务器网页管理台（单文件、零构建）：概览 / 检索 / Agent Bot / 决策 / 用户。

页面本身公开（方便打开），所有数据通过 REST 取，令牌存在浏览器 localStorage，
请求带 Authorization: Bearer <令牌>；多用户模式下每个用户只看自己的库。
"""

from __future__ import annotations

HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>sg-mem 管理台</title>
<link rel="stylesheet" href="/static/bootstrap.min.css">
<style>
  :root {
    --bg:#f6f7fb; --panel:#ffffff; --panel2:#fbfcfe; --line:#e5e7ef; --text:#1f2937; --muted:#6b7280;
    --accent:#2563eb; --accent-soft:#eff6ff; --ok:#16a34a; --warn:#d97706; --danger:#dc2626;
    --radius:12px; --shadow:0 1px 2px rgba(15,23,42,.04), 0 6px 16px rgba(15,23,42,.04);
  }
  * { box-sizing: border-box; }
  body { margin:0; font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); }
  header { position:sticky; top:0; z-index:10; display:flex; flex-wrap:wrap; gap:10px; align-items:center; padding:14px 24px; background:rgba(255,255,255,.92); border-bottom:1px solid var(--line); backdrop-filter:blur(8px); }
  header h1 { font-size:18px; margin:0 10px 0 0; font-weight:700; letter-spacing:.2px; }
  header input { width:260px; }
  main { padding:20px 24px 40px; max-width:1360px; margin:0 auto; }
  .app-shell { display:flex; gap:20px; align-items:flex-start; margin-top:8px; }
  .sidebar { width:220px; flex:0 0 220px; background:var(--panel); border:1px solid var(--line); border-radius:var(--radius); box-shadow:var(--shadow); padding:12px; position:sticky; top:76px; }
  .sidebar-group + .sidebar-group { margin-top:14px; padding-top:12px; border-top:1px solid var(--line); }
  .sidebar-label { font-size:12px; color:var(--muted); padding:4px 10px; margin-bottom:6px; font-weight:600; letter-spacing:.2px; }
  .nav-item { display:block; width:100%; text-align:left; padding:10px 12px; border:1px solid transparent; border-radius:10px; background:transparent; color:#4b5563; cursor:pointer; font-weight:500; margin:2px 0; }
  .nav-item:hover { background:#f3f6ff; color:var(--accent); }
  .nav-item.active { background:var(--accent-soft); border-color:#bfdbfe; color:var(--accent); }
  .content { flex:1; min-width:0; }
  .content > section { margin-top:0; }
  section[hidden] { display:none !important; }
  .row { display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-left:0; margin-right:0; }
  input, textarea, select, button { background:#fff; color:var(--text); border:1px solid #d1d5db; border-radius:10px; padding:9px 12px; font:inherit; transition:.15s ease; }
  input:focus, textarea:focus, select:focus { outline:none; border-color:#93c5fd; box-shadow:0 0 0 3px rgba(37,99,235,.08); }
  textarea { width:100%; min-height:110px; resize:vertical; }
  button { cursor:pointer; background:#fff; }
  button:hover { border-color:#9ca3af; background:#fafafa; }
  button.primary { background:var(--accent); border-color:var(--accent); color:#fff; font-weight:500; }
  button.primary:hover { background:#1d4ed8; }
  .cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:14px; }
  .card { border:1px solid var(--line); border-radius:var(--radius); padding:18px; background:var(--panel); box-shadow:var(--shadow); }
  .card b { display:block; font-size:28px; margin-top:6px; font-weight:700; }
  .muted { color:var(--muted); }
  .list { margin-top:14px; display:flex; flex-direction:column; gap:10px; }
  .item { border:1px solid var(--line); border-radius:var(--radius); padding:16px 18px; background:var(--panel); box-shadow:var(--shadow); }
  .item h3 { margin:0 0 6px; font-size:15px; font-weight:600; }
  .item pre { white-space:pre-wrap; word-break:break-word; margin:10px 0 0; color:#4b5563; max-height:280px; overflow:auto; background:#f9fafb; padding:10px; border-radius:8px; border:1px solid #f0f0f0; }
  .answer { border-left:4px solid var(--accent); padding:14px 16px; background:#f8fbff; border-radius:0 10px 10px 0; white-space:pre-wrap; }
  .tag { font-size:12px; color:var(--muted); }
  .err { color:var(--danger); }
  .pill { font-size:12px; padding:2px 10px; border-radius:999px; border:1px solid var(--line); margin-left:8px; background:#f9fafb; }
  .pill.on { color:var(--ok); border-color:#bbf7d0; background:#f0fdf4; }
  .pill.off { color:var(--warn); border-color:#fde68a; background:#fffbeb; }
  label { display:block; margin:10px 0 6px; color:#374151; font-size:13px; font-weight:500; }
  #gate .item { max-width:520px; margin:40px auto; padding:28px; }
  #gate h3 { font-size:20px; margin-bottom:4px; }
  #gate input { width:100%; }
  #appArea > section { margin-top:8px; }
  #overviewNote { margin-top:14px; }
  .item label { margin-top:10px; }
  .item input[type="text"], .item input[type="password"], .item select { width:100%; }
  @media (max-width: 900px) {
    .app-shell { flex-direction:column; }
    .sidebar { width:100%; flex:none; position:static; display:flex; flex-wrap:wrap; gap:6px; align-items:flex-start; }
    .sidebar-group { display:contents; }
    .sidebar-label { width:100%; margin-top:4px; }
    .nav-item { width:auto; margin:0; }
  }
  @media (max-width: 720px) {
    header { padding:12px 16px; }
    main { padding-left:16px; padding-right:16px; }
  }
</style>
</head>
<body>
<header>
  <h1>sg-mem 管理台</h1>
  <span id="status" class="muted">未登录</span>
  <span id="userInfo" class="muted" style="margin-left:auto"></span>
  <button id="logoutBtn" style="display:none">退出</button>
</header>
<main>
<section id="gate">
  <div class="item" id="gateInit" style="max-width:520px">
    <h3>初始化管理员</h3>
    <p class="muted">首次使用，请先创建管理员账号。</p>
    <label>管理员账号</label>
    <input id="initName" type="text" value="admin" style="width:100%">
    <label>管理员密码（至少 6 位）</label>
    <input id="initPass" type="password" style="width:100%" placeholder="设置密码">
    <label>确认密码</label>
    <input id="initPass2" type="password" style="width:100%" placeholder="再次输入密码">
    <div class="row" style="margin-top:10px"><button id="initBtn" class="primary">创建管理员并进入后台</button><span id="initMsg" class="muted"></span></div>
  </div>
  <div class="item" id="gateLogin" style="max-width:520px;display:none">
    <h3>登录后台</h3>
    <p class="muted">请输入管理员密码登录。</p>
    <label>密码</label>
    <input id="loginPass" type="password" style="width:100%" placeholder="管理员密码">
    <div class="row" style="margin-top:10px"><button id="loginBtn" class="primary">登录</button><span id="loginMsg" class="muted"></span></div>
  </div>
</section>
<div id="appArea" class="app-shell" style="display:none">
  <aside class="sidebar">
    <div class="sidebar-group">
      <div class="sidebar-label">工作台</div>
      <button class="nav-item active" data-tab="overview">概览</button>
      <button class="nav-item" data-tab="search">记忆检索</button>
      <button class="nav-item" data-tab="bot">Agent Bot</button>
      <button class="nav-item" data-tab="decision">决策</button>
    </div>
    <div class="sidebar-group">
      <div class="sidebar-label">管理</div>
      <button class="nav-item" data-tab="users">用户</button>
      <button class="nav-item" data-tab="settings">设置</button>
    </div>
  </aside>
  <div class="content">
<section id="overview">
  <div class="cards" id="cards"></div>
  <div id="setupChecklist" class="item" style="margin-top:14px;display:none"></div>
  <p class="muted" id="overviewNote"></p>
</section>

<section id="search" hidden>
  <div class="row">
    <input id="q" placeholder="检索词或问题" style="flex:1;min-width:220px">
    <select id="qType"><option value="">全部类型</option><option>preference</option><option>entity</option><option>event</option><option>experience</option><option>note</option><option>resource</option><option>decision</option></select>
    <button id="qGo" class="primary">检索</button>
  </div>
  <div class="list" id="qList"></div>
</section>

<section id="bot" hidden>
  <p class="muted">服务器端 agent：先检索记忆证据，再由服务器配置的 LLM 综合回答。agent 未启用时降级为检索结果。</p>
  <textarea id="botQuestion" placeholder="问点什么，例如：总结这个记忆库当前的部署偏好"></textarea>
  <div class="row" style="margin-top:8px">
    <button id="botAsk" class="primary">提问</button>
    <button id="botSummary">总结记忆库</button>
    <span id="botMeta" class="muted"></span>
  </div>
  <div id="botAnswer" class="answer" style="margin-top:12px;display:none"></div>
  <div class="list" id="botEvidence"></div>
</section>

<section id="decision" hidden>
  <p class="muted">服务器端决策：agent 根据记忆从候选项中选一个并给出理由，结果写入决策库。</p>
  <textarea id="decQuestion" placeholder="要决策的问题"></textarea>
  <textarea id="decOptions" placeholder="候选选项，一行一个" style="margin-top:8px"></textarea>
  <div class="row" style="margin-top:8px">
    <button id="decGo" class="primary">让 agent 决策</button>
    <span id="decMeta" class="muted"></span>
  </div>
  <div id="decResult" class="answer" style="margin-top:12px;display:none"></div>
</section>

<section id="users" hidden>
  <div class="row"><button id="usersRefresh">刷新用户</button><span class="muted">需要管理员登录（/api/users 只对 admin 开放）</span></div>
  <div class="list" id="usersList"></div>
</section>

<section id="settings" hidden>
  <p class="muted">后台设置（管理员）。保存后会自动重启服务生效。</p>
  <div class="item">
    <h3>存储 / 模式</h3>
    <label>数据目录（记忆库）</label>
    <input id="sDataDir" type="text" style="width:100%">
    <div class="row" style="margin-top:8px"><label style="margin:0"><input id="sMultiUser" type="checkbox"> 多用户（每用户独立库）</label></div>
    <label>管理员账号（初始化/重置）</label><input id="sAdminName" type="text" value="admin">
    <label>管理员密码（留空则不修改）</label><input id="sAdminPassword" type="password" placeholder="至少 6 位">
  </div>
  <div class="item">
    <h3>检索方式</h3>
    <select id="sEmbeddingMode" style="width:100%"><option value="builtin">内置关键词检索（本程序内置）</option><option value="remote">向量检索（OpenAI 兼容嵌入接口）</option></select>
    <div id="sEmbeddingRemote" style="margin-top:8px">
      <label>嵌入接口地址</label><input id="sEmbeddingBase" type="text" style="width:100%" placeholder="http://127.0.0.1:11434/v1">
      <label>嵌入模型</label><input id="sEmbeddingModel" type="text" style="width:100%" placeholder="bge-m3">
    </div>
  </div>
  <div class="item">
    <h3>LLM（agent / 蒸馏）</h3>
    <label>接口地址</label><input id="sLlmBase" type="text" style="width:100%" placeholder="https://api.deepseek.com/v1">
    <label>模型</label><input id="sLlmModel" type="text" style="width:100%" placeholder="deepseek-chat">
    <label>API Key / 环境变量名</label><input id="sLlmKey" type="password" style="width:100%" placeholder="sk-... 或环境变量名">
    <label style="margin-top:8px"><input id="sLlmKeyIsEnv" type="checkbox"> 上面填写的是环境变量名</label>
    <div class="row" style="margin-top:8px">
      <label style="margin:0"><input id="sAgentEnabled" type="checkbox"> 启用服务器 agent</label>
      <label style="margin:0"><input id="sCaptureEnabled" type="checkbox" checked> 对话自动捕获</label>
      <label style="margin:0"><input id="sAutoDistill" type="checkbox"> 自动蒸馏</label>
    </div>
  </div>
  <div class="row" style="margin-top:12px">
    <button id="sSave" class="primary">保存并重启</button>
    <button id="sReload">重新加载</button>
    <span id="sMsg" class="muted"></span>
  </div>
</section>
  </div>
</div>
</main>

<script>
const $ = (id) => document.getElementById(id)
const tokenKey = 'sgm_admin_token'
let token = localStorage.getItem(tokenKey) || ''
let health = null

function headers() {
  const h = { 'content-type': 'application/json' }
  if (token) h.authorization = 'Bearer ' + token
  return h
}

async function api(path, body, method) {
  const response = await fetch(path, { method: method || (body === undefined ? 'GET' : 'POST'), headers: headers(), body: body === undefined ? undefined : JSON.stringify(body) })
  let payload = {}
  try { payload = await response.json() } catch (e) {}
  if (response.status === 401) throw new Error('认证失败（HTTP 401）：密码错误或登录已失效，请重新登录。')
  if (!response.ok) throw new Error(payload.message || payload.error || ('HTTP ' + response.status))
  return payload
}

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
}

function showError(id, error) {
  $(id).innerHTML = '<p class="err">' + esc(error.message || error) + '</p>'
}

function showGate(mode) {
  $('gate').style.display = 'block'
  $('appArea').style.display = 'none'
  $('gateInit').style.display = mode === 'init' ? 'block' : 'none'
  $('gateLogin').style.display = mode === 'login' ? 'block' : 'none'
}
function showApp() {
  $('gate').style.display = 'none'
  $('appArea').style.display = 'block'
}
function setLoggedOut(message) {
  localStorage.removeItem(tokenKey)
  token = ''
  health = null
  $('status').textContent = '未登录'
  $('status').className = 'muted'
  $('userInfo').textContent = ''
  $('logoutBtn').style.display = 'none'
  showGate('login')
  if (message) { $('loginMsg').textContent = message; $('loginMsg').className = 'muted' }
}

async function doLogin(password) {
  token = String(password || '').trim()
  if (!token) { $('loginMsg').textContent = '请输入密码'; $('loginMsg').className = 'err'; return }
  $('loginMsg').textContent = '登录中…'
  $('loginMsg').className = 'muted'
  $('status').textContent = '登录中…'
  try {
    health = await api('/health')
  } catch (error) {
    localStorage.removeItem(tokenKey)
    token = ''
    $('status').textContent = '未登录'
    $('status').className = 'err'
    showGate('login')
    $('loginMsg').textContent = error.message
    $('loginMsg').className = 'err'
    return
  }
  localStorage.setItem(tokenKey, token)
  const who = health.user ? (health.user.name + ' (' + health.user.role + ')') : 'admin'
  $('status').textContent = '已登录'
  $('status').className = 'muted'
  $('userInfo').textContent = who + ' · v' + (health.version || '')
  $('logoutBtn').style.display = 'inline-block'
  $('loginPass').value = ''
  $('loginMsg').textContent = ''
  showApp()
  renderOverview()
  loadSettings()
}

function renderOverview() {
  if (!health) return
  const counts = health.counts || {}
  const agent = health.agent || {}
  const cards = [
    ['记忆条目', Object.values(counts).reduce((a, b) => a + b, 0)],
    ['决策记录', counts.decision || 0],
    ['捕获行', health.capture ? health.capture.lines : 0],
    ['服务器 agent', agent.enabled ? '已启用' : '未启用', agent.enabled ? 'on' : 'off'],
  ]
  $('cards').innerHTML = cards.map(([label, value, tone]) => '<div class="card"><span class="muted">' + esc(label) + '</span><b>' + esc(value) + '</b>' + (tone ? '<span class="pill ' + tone + '">' + esc(agent.model || '') + '</span>' : '') + '</div>').join('') +
    '<div class="card"><span class="muted">记忆库</span><pre style="margin:6px 0 0;white-space:pre-wrap">' + esc(health.dataDir) + '</pre></div>'
  $('overviewNote').textContent = agent.reason || ''
}

async function doSearch() {
  const query = $('q').value.trim()
  if (!query) return
  $('qList').innerHTML = '<p class="muted">检索中…</p>'
  try {
    const result = await api('/api/memory/search', { query, type: $('qType').value || undefined, limit: 20 })
    const rows = result.results || []
    $('qList').innerHTML = rows.length === 0 ? '<p class="muted">没有匹配。</p>' : rows.map((item, index) =>
      '<div class="item"><h3>' + esc(item.title) + '</h3><span class="tag">' + esc(item.type) + ' · ' + esc(item.uri) + ' · score ' + esc(item.score) + '</span>' +
      '<pre>' + esc(item.snippet) + '</pre><div class="row" style="margin-top:8px"><button data-read="' + esc(item.uri) + '">查看全文</button></div><div data-view="' + index + '"></div></div>'
    ).join('')
  } catch (error) { showError('qList', error) }
}

async function readEntry(uri, holder) {
  holder.innerHTML = '<p class="muted">读取中…</p>'
  try {
    const entry = await api('/api/memory/read', { uri })
    holder.innerHTML = '<pre>' + esc(entry.content) + '</pre>'
  } catch (error) { showErrorFor(holder, error) }
}

function showErrorFor(holder, error) {
  holder.innerHTML = '<p class="err">' + esc(error.message || error) + '</p>'
}

async function botAsk(summary) {
  const question = summary ? '请总结这个记忆库当前的核心内容（偏好、实体、事件、经验、决策）。' : $('botQuestion').value.trim()
  if (!question) return
  $('botMeta').textContent = summary ? '总结中…' : 'agent 思考中…'
  $('botAnswer').style.display = 'none'
  $('botEvidence').innerHTML = ''
  try {
    const result = await api('/api/memory/query', { question, limit: 8 })
    $('botMeta').textContent = '模式：' + result.mode + (result.model ? ' · ' + result.model : '') + (result.searchMode ? ' · 检索 ' + result.searchMode : '')
    $('botAnswer').style.display = 'block'
    $('botAnswer').textContent = result.answer || ('（agent 未给出回答）' + (result.note ? '\n' + result.note : ''))
    $('botEvidence').innerHTML = (result.evidence || []).map((item) =>
      '<div class="item"><h3>' + esc(item.title) + '</h3><span class="tag">' + esc(item.type) + ' · ' + esc(item.uri) + '</span><pre>' + esc(item.snippet) + '</pre></div>'
    ).join('') || '<p class="muted">没有检索到证据。</p>'
  } catch (error) {
    $('botMeta').textContent = '失败'
    showError('botAnswer', error)
    $('botAnswer').style.display = 'block'
  }
}

async function doDecision() {
  const question = $('decQuestion').value.trim()
  const options = $('decOptions').value.split('\n').map((line) => line.trim()).filter(Boolean)
  if (!question || options.length === 0) { $('decMeta').textContent = '需要问题 + 至少一个选项'; return }
  $('decMeta').textContent = '决策中…'
  $('decResult').style.display = 'none'
  try {
    const result = await api('/api/decision/solve', { question, options })
    $('decResult').style.display = 'block'
    $('decResult').textContent = (result.selected ? '选择：' + result.selected + '\n' : '') + (result.answer || '') + '\n\n理由：' + (result.rationale || '') + '\n\n记录：' + (result.uri || '')
    $('decMeta').textContent = '已写入决策库'
  } catch (error) { $('decMeta').textContent = '失败'; showError('decResult', error); $('decResult').style.display = 'block' }
}

async function loadUsers() {
  try {
    const result = await api('/api/users')
    $('usersList').innerHTML = (result.users || []).map((user) =>
      '<div class="item"><h3>' + esc(user.name) + ' <span class="pill">' + esc(user.role) + '</span></h3><span class="tag">' + esc(user.id) + ' · ' + esc(user.createdAt) + '</span></div>'
    ).join('') || '<p class="muted">没有用户。</p>'
  } catch (error) { showError('usersList', error) }
}

document.querySelectorAll('.nav-item').forEach((button) => button.addEventListener('click', () => {
  document.querySelectorAll('.nav-item').forEach((item) => item.classList.toggle('active', item === button))
  document.querySelectorAll('#appArea section').forEach((section) => { section.hidden = section.id !== button.dataset.tab })
}))
$('loginBtn').addEventListener('click', () => doLogin($('loginPass').value))
$('loginPass').addEventListener('keydown', (event) => { if (event.key === 'Enter') doLogin($('loginPass').value) })
$('logoutBtn').addEventListener('click', () => setLoggedOut('已退出登录'))
$('initBtn').addEventListener('click', async () => {
  const name = $('initName').value.trim() || 'admin'
  const p1 = $('initPass').value
  const p2 = $('initPass2').value
  if (p1.length < 6) { $('initMsg').textContent = '密码至少 6 位'; $('initMsg').className='err'; return }
  if (p1 !== p2) { $('initMsg').textContent = '两次密码不一致'; $('initMsg').className='err'; return }
  $('initMsg').textContent = '创建中…'; $('initMsg').className='muted'
  try {
    const r = await fetch('/api/bootstrap/init-admin', {method:'POST', headers:{'content-type':'application/json'}, body: JSON.stringify({name, password:p1})})
    const body = await r.json().catch(()=> ({}))
    if (!r.ok || body.ok === false) throw new Error(body.message || body.error || ('HTTP '+r.status))
    $('initMsg').textContent = '创建成功，正在登录…'
    await doLogin(p1)
  } catch (e) { $('initMsg').textContent = e.message; $('initMsg').className='err' }
})

async function boot() {
  try {
    const s = await (await fetch('/api/bootstrap/status')).json()
    if (!s.hasAdmin) { showGate('init'); $('status').textContent = '未初始化'; return }
    if (token) { await doLogin(token); return }
    $('status').textContent = '未登录'
    showGate('login')
  } catch (e) {
    if (token) { await doLogin(token); return }
    $('status').textContent = '未登录'
    showGate('login')
  }
}
boot()
$('qGo').addEventListener('click', doSearch)
$('q').addEventListener('keydown', (event) => { if (event.key === 'Enter') doSearch() })
$('qList').addEventListener('click', (event) => {
  const uri = event.target.dataset.read
  if (!uri) return
  const item = event.target.closest('.item')
  readEntry(uri, item.querySelector('[data-view]'))
})
$('botAsk').addEventListener('click', () => botAsk(false))
$('botSummary').addEventListener('click', () => botAsk(true))
$('decGo').addEventListener('click', doDecision)
$('usersRefresh').addEventListener('click', loadUsers)

function syncSEmbeddingMode(){ const remote=$('sEmbeddingMode').value==='remote'; $('sEmbeddingRemote').style.display=remote?'block':'none' }
$('sEmbeddingMode').addEventListener('change', syncSEmbeddingMode)

let configStatus = null

function renderChecklist() {
  const box = $('setupChecklist')
  if (!configStatus) { box.style.display = 'none'; return }
  const h = configStatus
  const emb = h.embedding || {}
  const llm = h.llm || {}
  const agent = h.agent || {}
  const cap = h.capture || {}
  const items = [
    { ok: !!(health && health.user), title: '管理员已初始化并登录', desc: '后台已可用。', action: null },
    { ok: !!(h.dataDir), title: '存储目录已设置', desc: h.dataDir ? ('当前：' + h.dataDir) : '请在设置中填写记忆库目录。', action: 'settings' },
    { ok: !emb.enabled || !!(emb.baseURL && emb.model), title: '检索方式已确认', desc: emb.enabled ? ('向量检索：' + (emb.model || '未填模型') + ' @ ' + (emb.baseURL || '未填地址')) : '当前使用本程序内置关键词检索（无需外部模型）。', action: 'settings' },
    { ok: !!(llm.baseURL && llm.model), title: 'LLM 已配置（可选）', desc: (llm.baseURL && llm.model) ? ('已配置：' + llm.model) : '未配置 LLM；不影响基础记忆存储/检索，但 Agent Bot 与自动蒸馏不可用。', action: 'settings', optional: true },
    { ok: !agent.enabled || !!(llm.baseURL && llm.model), title: 'Agent Bot 已确认（可选）', desc: agent.enabled ? '已启用服务器 Agent。' : '未启用；可在设置中开启（需要 LLM）。', action: 'settings', optional: true },
    { ok: cap.enabled !== false, title: '对话捕获已确认', desc: cap.enabled !== false ? '对话捕获已开启。' : '对话捕获已关闭。', action: 'settings', optional: true },
  ]
  const pending = items.filter(x => !x.ok)
  box.style.display = 'block'
  box.innerHTML = '<h3 style="margin:0 0 8px;font-size:15px">完善信息 <span class="muted" style="font-weight:400;font-size:13px">(' + (items.length - pending.length) + '/' + items.length + ' 已完成)</span></h3>'
    + '<div class="list" style="margin-top:8px">' + items.map(x => {
      const icon = x.ok ? '✅' : (x.optional ? '⬜' : '⚠️')
      const go = (!x.ok && x.action) ? ' <button data-goto="' + esc(x.action) + '" style="padding:2px 10px;font-size:12px">去设置</button>' : ''
      return '<div style="padding:10px 0;border-bottom:1px solid var(--line)"><div><span style="margin-right:8px">' + icon + '</span><b style="font-size:14px">' + esc(x.title) + '</b>' + go + '</div><div class="muted" style="margin:4px 0 0 26px">' + esc(x.desc) + '</div></div>'
    }).join('') + '</div>'
  box.querySelectorAll('[data-goto]').forEach(btn => btn.addEventListener('click', () => {
    document.querySelectorAll('.nav-item').forEach(x => x.classList.toggle('active', x.dataset.tab === btn.dataset.goto))
    document.querySelectorAll('#appArea section').forEach(s => { s.hidden = s.id !== btn.dataset.goto })
  }))
}

async function loadSettings() {
  try {
    const h = await api('/api/admin/config', {action:'read'})
    configStatus = h
    $('sDataDir').value = h.dataDir || '/data/ai/dsh/decision_library'
    $('sMultiUser').checked = !!h.multiUser
    const emb = h.embedding || {}
    $('sEmbeddingMode').value = emb.enabled ? 'remote' : 'builtin'
    $('sEmbeddingBase').value = emb.baseURL || 'http://127.0.0.1:11434/v1'
    $('sEmbeddingModel').value = emb.model || 'bge-m3'
    const llm = h.llm || {}
    $('sLlmBase').value = llm.baseURL || ''
    $('sLlmModel').value = llm.model || ''
    $('sAgentEnabled').checked = !!(h.agent && h.agent.enabled)
    const cap = h.capture || {}
    $('sCaptureEnabled').checked = cap.enabled !== false
    $('sAutoDistill').checked = !!cap.autoDistill
    syncSEmbeddingMode()
    $('sMsg').textContent = '已加载'
    renderChecklist()
  } catch (e) { $('sMsg').textContent = '加载失败：' + e.message; $('sMsg').className='err' }
}

async function saveSettings() {
  $('sMsg').textContent = '保存中…'; $('sMsg').className='muted'
  try {
    const body = {
      dataDir: $('sDataDir').value.trim(),
      multiUser: $('sMultiUser').checked,
      embedding: { enabled: $('sEmbeddingMode').value==='remote', baseURL: $('sEmbeddingBase').value.trim(), model: $('sEmbeddingModel').value.trim() },
      llm: { baseURL: $('sLlmBase').value.trim(), model: $('sLlmModel').value.trim() },
      agent: { enabled: $('sAgentEnabled').checked, baseURL: $('sLlmBase').value.trim(), model: $('sLlmModel').value.trim() },
      capture: { enabled: $('sCaptureEnabled').checked, autoDistill: $('sAutoDistill').checked }
    }
    const key = $('sLlmKey').value.trim()
    if (key) { if ($('sLlmKeyIsEnv').checked) body.llm.apiKeyEnv = key; else body.llm.apiKey = key }
    const adminName = $('sAdminName').value.trim()
    const adminPassword = $('sAdminPassword').value
    if (adminName) body.adminName = adminName
    if (adminPassword) body.adminPassword = adminPassword
    const r = await api('/api/admin/config', body)
    $('sMsg').textContent = '已保存，正在重启…'
    try { await api('/api/admin/restart', {}) } catch(e) {}
    setTimeout(()=>location.reload(), 2500)
  } catch (e) { $('sMsg').textContent = '保存失败：' + e.message; $('sMsg').className='err' }
}
$('sSave').addEventListener('click', saveSettings)
$('sReload').addEventListener('click', loadSettings)
</script>
</body>
</html>
'''



HOME_HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>sg-mem · 简单记忆</title>
<link rel="stylesheet" href="/static/bootstrap.min.css">
<style>
  :root {
    --bg:#f6f7fb; --panel:#ffffff; --line:#e5e7ef; --text:#1f2937; --muted:#6b7280;
    --accent:#2563eb; --accent-soft:#eff6ff; --radius:14px;
    --shadow:0 1px 2px rgba(15,23,42,.04), 0 8px 24px rgba(15,23,42,.05);
  }
  * { box-sizing:border-box; }
  body { margin:0; font:15px/1.75 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); }
  .wrap { max-width:960px; margin:0 auto; padding:56px 24px 72px; }
  .hero { margin-bottom:28px; }
  .badge { display:inline-block; padding:4px 10px; border-radius:999px; background:var(--accent-soft); color:var(--accent); font-size:12px; font-weight:600; margin-bottom:14px; border:1px solid #bfdbfe; }
  h1 { margin:0 0 10px; font-size:40px; line-height:1.2; letter-spacing:.2px; }
  .sub { color:var(--muted); margin:0 0 18px; font-size:18px; }
  .lead { font-size:16px; color:#374151; max-width:780px; }
  .actions { display:flex; gap:12px; flex-wrap:wrap; margin:24px 0 8px; }
  .btn-main { display:inline-block; padding:10px 18px; border-radius:10px; text-decoration:none; font-weight:600; border:1px solid #d1d5db; color:var(--text); background:#fff; }
  .btn-main.primary { background:var(--accent); border-color:var(--accent); color:#fff; }
  .btn-main:hover { text-decoration:none; filter:brightness(.98); }
  .cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:16px; margin:30px 0; }
  .card-link { display:block; padding:20px; border:1px solid var(--line); border-radius:var(--radius); background:var(--panel); color:inherit; text-decoration:none; box-shadow:var(--shadow); transition:.15s ease; }
  .card-link:hover { border-color:#93c5fd; transform:translateY(-1px); text-decoration:none; color:inherit; }
  .card-link h3 { margin:0 0 8px; font-size:17px; color:var(--accent); }
  .card-link p { margin:0; color:var(--muted); font-size:14px; line-height:1.7; }
  h2 { font-size:20px; margin:34px 0 12px; }
  code, pre { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }
  code { background:#f3f4f6; padding:2px 6px; border-radius:6px; font-size:.92em; }
  pre { background:#f8fafc; color:#1f2937; border:1px solid var(--line); border-radius:12px; padding:16px; overflow:auto; font-size:13px; line-height:1.7; }
  pre code { background:transparent; padding:0; }
  .muted { color:var(--muted); }
  a { color:var(--accent); }
  ul { padding-left:20px; margin:10px 0; }
  li { margin:6px 0; }
  .footer { margin-top:36px; padding-top:18px; border-top:1px solid var(--line); color:var(--muted); font-size:13px; }
</style>
</head>
<body>
  <div class="wrap">
    <div class="hero">
      <span class="badge">Simple Agent Memory</span>
      <h1>sg-mem</h1>
      <p class="sub">给 Agent 用的本地记忆服务</p>
      <p class="lead">sg-mem 是一个独立运行的记忆后端：把记忆以 Markdown 落盘，提供检索、对话捕获与可选的 LLM 蒸馏/决策能力。DSH 插件、CLI、任何 MCP 客户端都能接入同一份记忆库。</p>
      <div class="actions">
        <a class="btn-main primary" href="/admin">进入管理台</a>
        <a class="btn-main" href="/health">查看健康状态</a>
      </div>
    </div>

    <div class="cards">
      <a class="card-link" href="/admin">
        <h3>管理台 /admin</h3>
        <p>首次打开先初始化管理员；登录后查看概览、检索记忆、与 Agent Bot 对话、管理用户与设置。</p>
      </a>
      <a class="card-link" href="/health">
        <h3>健康检查 /health</h3>
        <p>查看服务版本、运行状态与条目统计（多用户模式下需令牌）。</p>
      </a>
      <a class="card-link" href="/mcp" onclick="event.preventDefault();alert('MCP 接口请使用 POST /mcp（JSON-RPC）');">
        <h3>MCP-HTTP /mcp</h3>
        <p>面向 MCP 客户端的 JSON-RPC 接口，支持 tools/list 与 tools/call。</p>
      </a>
    </div>

    <h2>接口</h2>
    <ul>
      <li><code>POST /api/memory/*</code> — 记忆的写入/读取/编辑/检索/列表/删除</li>
      <li><code>POST /api/memory/query</code> — 服务器端记忆召回（agent 启用时综合回答）</li>
      <li><code>POST /api/decision/ask</code>、<code>/api/decision/answer</code> — 决策问答与记录</li>
      <li><code>POST /mcp</code> — MCP-HTTP（JSON-RPC，tools/list + tools/call）</li>
      <li><code>POST /api/capture</code> — 对话捕获上报</li>
    </ul>

    <h2>快速接入</h2>
<pre><code>curl http://127.0.0.1:31799/health

# MCP-HTTP（列出工具）
curl -X POST http://127.0.0.1:31799/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'</code></pre>

    <div class="footer">sg-mem-server · Python 标准库零依赖 · 本地静态资源（含 Bootstrap）随服务提供。</div>
  </div>
</body>
</html>'''
SETUP_HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>sg-mem 安装向导</title>
<link rel="stylesheet" href="/static/bootstrap.min.css">
<style>
  body { margin:0; font:14px/1.6 -apple-system,"Segoe UI",sans-serif; background:#0f1115; color:#e6e9ef; }
  main { max-width:820px; margin:0 auto; padding:28px 18px 60px; }
  h1 { font-size:22px; margin:0 0 4px; }
  .muted { color:#8b93a1; }
  .step { border:1px solid #262c36; border-radius:12px; background:#161a21; padding:16px; margin:16px 0; }
  .step h2 { font-size:15px; margin:0 0 10px; }
  label { display:block; margin:8px 0 4px; color:#b8c0cc; }
  input[type=text], input[type=password] { width:100%; box-sizing:border-box; background:#0f1115; color:#e6e9ef; border:1px solid #262c36; border-radius:8px; padding:8px 10px; font:inherit; }
  .row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
  button { background:#161a21; color:#e6e9ef; border:1px solid #262c36; border-radius:8px; padding:8px 14px; cursor:pointer; font:inherit; }
  button.primary { border-color:#4c8dff; color:#4c8dff; }
  pre { white-space:pre-wrap; word-break:break-word; background:#0f1115; border:1px solid #262c36; border-radius:8px; padding:10px; max-height:240px; overflow:auto; }
  .ok { color:#3fb950; } .bad { color:#ff7b72; }
</style>
</head>
<body>
<main>
  <h1>sg-mem 安装向导</h1>
  <p class="muted">配置记忆库目录、检索方式、可选 LLM 与功能开关。配置与记忆目录分开保存；保存后会自动重启服务生效。</p>
  <div id="status" class="muted" style="margin:12px 0"></div>

  <div class="step">
    <h2>① 储存目录</h2>
    <label>数据目录（绝对路径）</label>
    <input id="dataDir" type="text" placeholder="/home/user/.dsh/decision_library">
    <div class="row" style="margin-top:8px"><label style="margin:0"><input id="multiUser" type="checkbox"> 多用户（每用户独立库）</label>
      <button id="probeStorage">检测目录</button><span id="outStorage" class="muted"></span></div>
    <div id="adminInitBox" style="margin-top:10px">
      <label>管理员账号（首次初始化）</label>
      <input id="adminName" type="text" value="admin" placeholder="admin">
      <label>管理员密码（首次初始化时设置，至少 6 位）</label>
      <input id="adminPassword" type="password" placeholder="设置管理员密码">
      <p class="muted" style="margin:6px 0 0">多用户模式首次启用时在这里设置管理员密码；后续登录管理台使用该密码。</p>
    </div>
  </div>

  <div class="step">
    <h2>② 检索方式</h2>
    <label>模式</label>
    <select id="embeddingMode" style="width:100%;box-sizing:border-box;background:#0f1115;color:#e6e9ef;border:1px solid #262c36;border-radius:8px;padding:8px 10px;font:inherit">
      <option value="builtin">内置关键词检索（本程序内置，无需模型/无需外部服务）</option>
      <option value="remote">向量检索（OpenAI 兼容嵌入接口，可接本机 Ollama/LM Studio 或在线 API）</option>
    </select>
    <div id="embeddingRemote" style="display:none;margin-top:8px">
      <label>接口地址</label><input id="embeddingBase" type="text" value="http://127.0.0.1:11434/v1" placeholder="http://127.0.0.1:11434/v1">
      <label>模型</label>
      <input id="embeddingModel" type="text" value="bge-m3" list="embeddingModelList" placeholder="选择或输入模型名">
      <datalist id="embeddingModelList">
        <option value="bge-m3"></option>
        <option value="nomic-embed-text"></option>
        <option value="text-embedding-3-small"></option>
        <option value="text-embedding-3-large"></option>
        <option value="bge-large-zh-v1.5"></option>
      </datalist>
      <div class="row" style="margin-top:8px"><button id="probeEmbedding">检测嵌入</button><span id="outEmbedding" class="muted"></span></div>
    </div>
    <p class="muted" id="embeddingBuiltinHint" style="margin:8px 0 0">当前使用本程序内置的关键词检索，无需额外模型。</p>
  </div>

  <div class="step">
    <h2>③ LLM 模型（服务器 agent / 蒸馏）</h2>
    <p class="muted" style="margin:0 0 8px">可选。填写后可启用服务器 agent（memory_query 综合回答）与自动蒸馏；不填也能正常使用记忆存储与关键词检索。</p>
    <label>接口地址</label><input id="llmBase" type="text" placeholder="https://api.deepseek.com/v1" list="llmBaseList">
    <datalist id="llmBaseList">
      <option value="https://api.deepseek.com/v1"></option>
      <option value="https://api.openai.com/v1"></option>
      <option value="http://127.0.0.1:11434/v1"></option>
    </datalist>
    <label>模型</label><input id="llmModel" type="text" placeholder="deepseek-chat" list="llmModelList">
    <datalist id="llmModelList">
      <option value="deepseek-chat"></option>
      <option value="deepseek-reasoner"></option>
      <option value="gpt-4o-mini"></option>
      <option value="qwen2.5:7b"></option>
    </datalist>
    <label>密钥（直接填，或填环境变量名）</label>
    <div class="row"><input id="llmKey" type="password" placeholder="sk-… 或 DEEPSEEK_API_KEY" style="flex:1;min-width:220px">
      <label style="margin:0"><input id="llmKeyIsEnv" type="checkbox"> 这是环境变量名</label></div>
    <div class="row" style="margin-top:8px"><button id="probeLLM">检测 LLM</button><span id="outLLM" class="muted"></span></div>
  </div>

  <div class="step">
    <h2>④ 功能开关</h2>
    <label><input id="captureEnabled" type="checkbox" checked> 对话自动捕获</label>
    <label><input id="autoDistill" type="checkbox"> 捕获自动蒸馏（需要 LLM）</label>
    <label><input id="agentEnabled" type="checkbox"> 服务器 agent（memory_query / decision_solve）</label>
  </div>

  <div class="row">
    <button id="apply" class="primary">应用配置</button>
    <button id="selfcheck">自检</button>
    <button id="restart">重启服务</button>
    <span id="outApply" class="muted"></span>
  </div>
  <pre id="result" style="display:none"></pre>
</main>
<script>
const setupToken = "__SETUP_TOKEN__"
const $ = (id) => document.getElementById(id)
const out = (id, ok, message) => { const node = $(id); node.className = ok ? 'ok' : 'bad'; node.textContent = message }

async function call(path, payload) {
  const response = await fetch(path, { method: payload === undefined ? 'GET' : 'POST', headers: { 'content-type': 'application/json', 'x-setup-token': setupToken }, body: payload === undefined ? undefined : JSON.stringify(payload) })
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(body.message || body.error || ('HTTP ' + response.status))
  return body
}

function storageConfig() { return { dataDir: $('dataDir').value.trim(), multiUser: $('multiUser').checked } }
function embeddingMode() { return $('embeddingMode').value }
function syncEmbeddingMode() { const remote = embeddingMode() === 'remote'; $('embeddingRemote').style.display = remote ? 'block' : 'none'; $('embeddingBuiltinHint').style.display = remote ? 'none' : 'block' }
function embeddingConfig() { return { embedding: { enabled: embeddingMode() === 'remote', provider: 'openai-compatible', baseURL: $('embeddingBase').value.trim(), model: $('embeddingModel').value.trim() } } }
function llmConfig() {
  const key = $('llmKey').value.trim()
  const section = { enabled: true, baseURL: $('llmBase').value.trim(), model: $('llmModel').value.trim() }
  if (key) { if ($('llmKeyIsEnv').checked) section.apiKeyEnv = key; else section.apiKey = key }
  return section
}

async function load() {
  try {
    const state = await call('/api/setup/status')
    $('status').textContent = '当前数据目录：' + state.dataDir + (state.completed ? '（已完成安装）' : '')
    const emb = state.embedding || {}
    $('embeddingMode').value = emb.enabled ? 'remote' : 'builtin'
    if (emb.baseURL) $('embeddingBase').value = emb.baseURL
    if (emb.model) $('embeddingModel').value = emb.model
    syncEmbeddingMode()
    const llm = state.llm || {}
    if (llm.baseURL) $('llmBase').value = llm.baseURL
    if (llm.model) $('llmModel').value = llm.model
  } catch (error) { $('status').textContent = '状态读取失败：' + error.message }
}

async function probe(kind, config, outId) {
  out(outId, false, '检测中…')
  try { const result = await call('/api/setup/test', { kind, config }); out(outId, result.ok, result.ok ? '通过：' + JSON.stringify(result) : result.message) }
  catch (error) { out(outId, false, error.message) }
}

async function apply() {
  const config = { ...storageConfig(), ...embeddingConfig() }
  const llm = llmConfig()
  config.llm = llm
  config.agent = { enabled: $('agentEnabled').checked, baseURL: llm.baseURL, model: llm.model, ...(llm.apiKey ? { apiKey: llm.apiKey } : {}), ...(llm.apiKeyEnv ? { apiKeyEnv: llm.apiKeyEnv } : {}) }
  config.capture = { enabled: $('captureEnabled').checked, autoDistill: $('autoDistill').checked }
  const adminName = $('adminName').value.trim()
  const adminPassword = $('adminPassword').value
  if (adminName) config.adminName = adminName
  if (adminPassword) config.adminPassword = adminPassword
  $('outApply').textContent = '写入中…'
  try {
    const result = await call('/api/setup/apply', config)
    $('result').style.display = 'block'
    $('result').textContent = JSON.stringify(result, null, 2)
    if (result.restartRequired) {
      $('outApply').textContent = '已写入配置，正在重启服务…'
      await restartServer(true)
    } else {
      $('outApply').textContent = '已写入，即将进入管理台…'
      setTimeout(() => { location.href = '/admin' }, 800)
    }
  } catch (error) { $('outApply').textContent = '失败：' + error.message }
}

async function restartServer(auto) {
  $('outApply').textContent = '正在重启服务…'
  try {
    const result = await call('/api/setup/restart', {})
    $('outApply').textContent = (result.message || '服务正在重启…') + ' 即将进入管理台…'
    setTimeout(() => { location.href = '/admin' }, 2500)
  } catch (error) { $('outApply').textContent = '重启失败：' + error.message + (auto ? '（配置已保存，可手动重启后进入 /admin）' : '') }
}

async function selfcheck() {
  $('result').style.display = 'block'
  $('result').textContent = '自检中…'
  try { $('result').textContent = JSON.stringify(await call('/api/setup/selfcheck', {}), null, 2) }
  catch (error) { $('result').textContent = '自检失败：' + error.message }
}

$('probeStorage').addEventListener('click', () => probe('storage', storageConfig(), 'outStorage'))
$('probeEmbedding').addEventListener('click', () => probe('embedding', embeddingConfig(), 'outEmbedding'))
$('embeddingMode').addEventListener('change', syncEmbeddingMode)
$('probeLLM').addEventListener('click', () => probe('llm', { llm: llmConfig() }, 'outLLM'))
$('apply').addEventListener('click', apply)
$('selfcheck').addEventListener('click', selfcheck)
$('restart').addEventListener('click', restartServer)
load()
</script>
</body>
</html>
'''
