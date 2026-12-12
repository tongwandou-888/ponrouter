/* PON_Router 控制台前端逻辑（原生 JS，无框架依赖） */
const API = '';
let TOKEN = localStorage.getItem('ponr_token') || '';

/* ---------- 基础请求 ---------- */
async function api(path, {method='GET', body=null, auth=true}={}){
  const headers = {'Content-Type':'application/json'};
  if(auth && TOKEN) headers['Authorization'] = 'Bearer ' + TOKEN;
  const res = await fetch(API + path, {method, headers, body: body?JSON.stringify(body):null});
  if(res.status === 401){ logout(); throw new Error('未登录'); }
  const data = await res.json().catch(()=>({}));
  if(!res.ok) throw new Error(data.detail || ('HTTP '+res.status));
  return data;
}
function toast(msg, err=false){
  const t = document.getElementById('toast');
  t.textContent = msg; t.className = 'toast' + (err?' err':'');
  clearTimeout(t._t); t._t = setTimeout(()=>t.classList.add('hidden'), 2600);
}
const $ = s => document.querySelector(s);
const esc = s => String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

/* ---------- 登录 ---------- */
$('#login-btn').onclick = async () => {
  const u = $('#login-user').value.trim(), p = $('#login-pass').value;
  const btn = $('#login-btn'); btn.disabled = true; btn.innerHTML = '<span class="spin"></span> 登录中';
  try{
    const r = await api('/api/login', {method:'POST', body:{username:u, password:p}, auth:false});
    TOKEN = r.token; localStorage.setItem('ponr_token', TOKEN);
    $('#login-msg').textContent = '';
    bootApp(r.user);
  }catch(e){ $('#login-msg').textContent = e.message; }
  finally{ btn.disabled = false; btn.textContent = '登 录'; }
};
$('#login-pass').addEventListener('keydown', e=>{ if(e.key==='Enter') $('#login-btn').click(); });

function logout(){
  TOKEN=''; localStorage.removeItem('ponr_token');
  $('#app-view').classList.add('hidden'); $('#login-view').classList.remove('hidden');
  $('#login-pass').value='';
}
$('#logout-btn').onclick = logout;

async function bootApp(user){
  if(user?.must_change){ toast('请尽快在"系统与日志"中修改默认密码'); }
  $('#login-view').classList.add('hidden'); $('#app-view').classList.remove('hidden');
  $('#user-badge').textContent = user?.username || 'admin';
  try{ const info = await api('/api/system/info'); $('#run-mode').textContent = info.run_mode; }catch(e){}
  nav('dashboard');
}

/* ---------- 导航 ---------- */
$('#nav').addEventListener('click', e=>{
  const a = e.target.closest('a[data-page]'); if(!a) return;
  document.querySelectorAll('#nav a').forEach(x=>x.classList.remove('active'));
  a.classList.add('active'); nav(a.dataset.page);
});
function nav(page){
  const map = {dashboard:'仪表盘', tr069:'TR069 配置向导', cpe:'光猫管理', adapters:'CPE 适配库', olt:'OLT 管理', system:'系统与日志'};
  $('#page-title').textContent = map[page] || page;
  ({dashboard:pgDashboard, tr069:pgTr069, cpe:pgCpe, adapters:pgAdapters, olt:pgOlt, system:pgSystem})[page]();
}

/* ---------- 仪表盘 ---------- */
async function pgDashboard(){
  const c = $('#page-container'); c.innerHTML = '<div class="card">加载中…</div>';
  try{
    const d = await api('/api/dashboard');
    const tr069ready = d.tr069.configured;
    c.innerHTML = `
    <div class="grid c4">
      ${stat('在线光猫', d.cpe_online, 'ok')}
      ${stat('离线/告警', d.cpe_offline, d.cpe_offline>0?'danger':'')}
      ${stat('光猫总数', d.cpe_total)}
      ${stat('OLT 在线', d.olt_online + ' / ' + d.olt_total)}
    </div>
    <div class="grid c2" style="grid-template-columns:1.4fr 1fr;margin-top:16px">
      <div class="card">
        <h3>TR069 就绪状态</h3>
        <div class="steps"><ul>
          ${readyItem('VLAN / 接口配置', tr069ready, tr069ready?`网关 ${d.tr069.ipaddr||''}`:'未配置，请运行配置向导')}
          ${readyItem('ACS 服务 (go-acs)', d.acs.running, d.acs.running?`CWMP :${d.acs.cwmp_port} · 面板 :${d.acs.panel_port}`:'未运行')}
          ${readyItem('CPE 纳管', d.cpe_total>0, `${d.cpe_total} 台已纳管`)}
        </ul></div>
        <button class="btn primary" style="margin-top:12px" onclick="document.querySelector('[data-page=tr069]').click()">前往 TR069 配置向导</button>
      </div>
      <div class="card">
        <h3>运行信息</h3>
        <div class="ev">运行模式：<span class="pill">${esc(d.acs.mode)}</span></div>
        <div class="ev">CWMP 端口：${d.acs.cwmp_port}</div>
        <div class="ev">ACS 面板端口：${d.acs.panel_port}</div>
        <div class="ev" style="margin-top:12px">提示：在 OpenWrt 真机上，这里会显示真实的 UCI 配置与进程状态。</div>
      </div>
    </div>`;
  }catch(e){ c.innerHTML = `<div class="card" style="color:var(--danger)">${esc(e.message)}</div>`; }
}
function stat(k,v,cls=''){ return `<div class="card stat"><div class="k">${k}</div><div class="v ${cls}">${v}</div></div>`; }
function readyItem(name, ok, detail){
  return `<li><span class="tick">${ok?'✓':'○'}</span><div><b>${esc(name)}</b><div class="ev">${esc(detail)}</div></div></li>`;
}

/* ---------- TR069 向导 ---------- */
async function pgTr069(){
  const c = $('#page-container');
  c.innerHTML = `
  <div class="card">
    <h3>TR069 一键就绪配置</h3>
    <div class="sub">参考秒开模式：创建 TR069 VLAN → 开 DHCP 池 → dnsmasq 域名重定向把光猫 ACS 地址劫持到本地。全程幂等，可先"预览"再"应用"。</div>
    <div class="form-row">
      <div class="field2"><label>TR069 VLAN</label><input id="w-vlan" type="number" value="46"></div>
      <div class="field2"><label>网段前缀</label><input id="w-base" value="192.168.46"></div>
      <div class="field2"><label>子网掩码</label>
        <select id="w-prefix"><option value="24">/24 (≤250台)</option><option value="23">/23 (≤500台)</option><option value="22">/22 (≤1000台)</option><option value="21">/21 (≤2K台)</option></select>
      </div>
    </div>
    <div class="form-row two">
      <div class="field2"><label>ACS 域名（光猫预设地址，将被劫持）</label><input id="w-domain" value="acs.ponrouter.local"></div>
      <div class="field2"><label>ACS IP（留空则用网关）</label><input id="w-acsip" placeholder="自动"></div>
    </div>
    <div class="row" style="margin-top:6px">
      <button class="btn" id="btn-plan">① 预览地址规划</button>
      <button class="btn" id="btn-dry">② 试运行（不改系统）</button>
      <button class="btn primary" id="btn-apply">③ 应用配置</button>
      <button class="btn danger" id="btn-rollback">回滚</button>
    </div>
    <div id="tr069-out" style="margin-top:18px"></div>
  </div>`;

  const getReq = dry => ({
    vlan:+$('#w-vlan').value, base:$('#w-base').value, prefix_len:+$('#w-prefix').value,
    redirect_domain:$('#w-domain').value, acs_ip:$('#w-acsip').value||null, dry_run:dry
  });

  $('#btn-plan').onclick = async ()=>{
    try{
      const p = await api('/api/tr069/plan',{method:'POST',body:getReq(true)});
      $('#tr069-out').innerHTML = `<div class="card" style="background:#f8fafc">
        <b>地址规划（VLAN ${p.vlan}）</b>
        <div class="ev">网段 ${p.cidr} · 掩码 ${p.netmask}</div>
        <div class="ev">网关 ${p.gateway} · DHCP 池 ${p.pool_start} ~ ${p.pool_end}</div>
        <div class="ev">可容纳终端：${p.capacity} 个</div></div>`;
    }catch(e){ toast(e.message,true); }
  };
  const run = async dry=>{
    try{
      const r = await api('/api/tr069/provision',{method:'POST',body:getReq(dry)});
      const title = dry?'试运行完成（未改系统）':'配置已应用';
      const steps = r.steps.map(s=>readyItem(s.step, s.ok, s.detail)).join('');
      $('#tr069-out').innerHTML = `
        <div class="card" style="background:${dry?'#f8fafc':'#f0fdf4'}">
          <h3>${title}</h3>
          <div class="ev">ACS URL：<span class="mono">${esc(r.acs_url)}</span></div>
          <div class="ev">重定向域名：<span class="mono">/${esc(r.redirect_domain)}/</span></div>
          <ul class="steps">${steps}</ul>
          ${r.runner_log && r.runner_log.length ? `<div class="sec-title">底层执行计划</div><pre>${esc(r.runner_log.join('\n'))}</pre>`:''}
        </div>`;
      toast(title);
    }catch(e){ toast(e.message,true); }
  };
  $('#btn-dry').onclick = ()=>run(true);
  $('#btn-apply').onclick = ()=>{ if(confirm('确认应用到系统？将修改网络配置。')) run(false); };
  $('#btn-rollback').onclick = async ()=>{ if(!confirm('确认回滚 TR069 配置？')) return;
    try{ const r = await api('/api/tr069/rollback',{method:'POST'}); toast(r.detail||'已回滚'); }catch(e){ toast(e.message,true); } };
}

/* ---------- 光猫管理 ---------- */
async function pgCpe(){
  const c = $('#page-container'); c.innerHTML = '<div class="card">加载中…</div>';
  try{
    const list = await api('/api/cpe');
    const rows = list.map(d=>`<tr>
      <td><span class="dot ${d.online?'on':'off'}"></span>${d.online?'在线':'离线'}</td>
      <td class="mono">${esc(d.serial)}</td>
      <td>${esc(d.manufacturer)}</td>
      <td>${esc(d.model)}</td>
      <td>${esc(d.optical_rx||'-')}</td>
      <td>${esc(d.temp||'-')}</td>
      <td>${esc(d.wan_ip||'-')}</td>
      <td class="mono">${esc(d.sw_version||'-')}</td>
      <td class="row" style="gap:6px">
        <button class="btn sm" onclick="probeCpe('${esc(d.serial)}','${esc(d.manufacturer)}')">自动适配</button>
        <button class="btn sm" onclick="rebootCpe('${esc(d.serial)}')">重启</button>
      </td>
    </tr>`).join('');
    c.innerHTML = `<div class="card">
      <div class="row between"><h3>光猫列表 · 共 ${list.length} 台</h3><button class="btn sm" onclick="pgCpe()">刷新</button></div>
      <table><thead><tr><th>状态</th><th>SN</th><th>厂商</th><th>型号</th><th>光功率(Rx)</th><th>温度</th><th>WAN IP</th><th>软件版本</th><th>操作</th></tr></thead>
      <tbody>${rows||'<tr><td colspan=9 style="color:var(--muted)">暂无光猫</td></tr>'}</tbody></table>
    </div>
    <div id="probe-out" style="margin-top:16px"></div>`;
  }catch(e){ c.innerHTML = `<div class="card" style="color:var(--danger)">${esc(e.message)}</div>`; }
}
async function rebootCpe(serial){
  if(!confirm('确认重启光猫 '+serial+'？')) return;
  try{ const r = await api(`/api/cpe/${serial}/reboot`,{method:'POST'}); toast(r.detail||'已下发重启'); }catch(e){ toast(e.message,true); }
}
async function probeCpe(serial, manu){
  const out = $('#probe-out'); out.innerHTML = '<div class="card">正在探测参数树…</div>';
  try{
    const r = await api('/api/cpe/probe',{method:'POST',body:{serial, manufacturer:manu}});
    const d = r.draft;
    const evRows = Object.entries(r.evidence).map(([k,v])=>`<tr>
      <td>${esc(k)}</td><td class="mono" style="font-size:12px">${esc(v.path||'—')}</td>
      <td>${v.value?esc(v.value):'—'}</td><td>${(v.confidence*100).toFixed(0)}%</td></tr>`).join('');
    out.innerHTML = `<div class="card" style="border-color:var(--brand)">
      <div class="row between"><h3>自动探测结果 · ${esc(serial)}</h3><span class="badge ${r.confidence>=0.8?'ok':'warn'}">置信度 ${(r.confidence*100).toFixed(0)}%</span></div>
      <div class="ev">厂商判定：<b>${esc(r.vendor)}</b>（${esc(r.vendor_reason)}） · 数据模型：${esc(r.data_model)} · 参数数：${r.param_count}</div>
      <div class="sec-title">关键节点命中证据</div>
      <table><thead><tr><th>语义字段</th><th>参数路径</th><th>示例值</th><th>置信度</th></tr></thead><tbody>${evRows}</tbody></table>
      <div class="sec-title">适配草案（确认后入库）</div>
      <pre>${esc(JSON.stringify(d,null,2))}</pre>
      <div class="row" style="margin-top:12px">
        <button class="btn primary" onclick='confirmAdapter(${JSON.stringify(JSON.stringify(d))})'>确认并入库</button>
        <span class="hint">入库后该型号将自动套用此参数映射。</span>
      </div></div>`;
  }catch(e){ out.innerHTML = `<div class="card" style="color:var(--danger)">${esc(e.message)}</div>`; }
}
async function confirmAdapter(draftJson){
  try{
    const d = JSON.parse(draftJson);
    await api('/api/adapters',{method:'POST',body:d});
    toast('适配已入库：'+d.name);
    document.querySelector('[data-page=adapters]').click();
  }catch(e){ toast(e.message,true); }
}

/* ---------- 适配库 ---------- */
async function pgAdapters(){
  const c = $('#page-container'); c.innerHTML = '<div class="card">加载中…</div>';
  try{
    const list = await api('/api/adapters');
    const rows = list.map(a=>`<tr>
      <td>${esc(a.name)}</td><td>${esc(a.vendor)}</td><td class="mono">${esc(a.model_pattern)}</td>
      <td>${a.builtin?'<span class="badge ghost">内置</span>':'<span class="badge">自定义</span>'}</td>
      <td class="mono" style="font-size:12px">${esc((a.optical_rx_path||'').slice(-40))}</td>
      <td>${a.builtin?'<span class="pill">保护</span>':`<button class="btn sm danger" onclick="delAdapter(${a.id})">删除</button>`}</td>
    </tr>`).join('');
    c.innerHTML = `
    <div class="card">
      <div class="row between"><h3>CPE 适配库 · ${list.length} 条</h3><button class="btn sm" onclick="pgAdapters()">刷新</button></div>
      <div class="sub">内置华为/中兴/烽火模板 + 自定义。光猫探测后可一键入库，也可在此手动补录。</div>
      <table><thead><tr><th>名称</th><th>厂商</th><th>型号匹配</th><th>来源</th><th>光功率路径</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table>
    </div>
    <div class="card" style="margin-top:16px">
      <h3>手动新增适配</h3>
      <div class="form-row"><div class="field2"><label>名称</label><input id="a-name" placeholder="华为 HG8245H"></div>
        <div class="field2"><label>厂商</label><input id="a-vendor" placeholder="Huawei"></div>
        <div class="field2"><label>型号匹配</label><input id="a-model" placeholder="HG8245*"></div></div>
      <div class="form-row two"><div class="field2"><label>光功率 Rx 路径</label><input id="a-rx" placeholder="...RXPower"></div>
        <div class="field2"><label>光功率 Tx 路径</label><input id="a-tx" placeholder="...TXPower"></div></div>
      <button class="btn primary" id="btn-add-adapter">新增适配</button>
    </div>`;
    $('#btn-add-adapter').onclick = async ()=>{
      try{
        await api('/api/adapters',{method:'POST',body:{
          name:$('#a-name').value, vendor:$('#a-vendor').value, model_pattern:$('#a-model').value,
          optical_rx_path:$('#a-rx').value, optical_tx_path:$('#a-tx').value } });
        toast('已新增'); pgAdapters();
      }catch(e){ toast(e.message,true); }
    };
  }catch(e){ c.innerHTML = `<div class="card" style="color:var(--danger)">${esc(e.message)}</div>`; }
}
async function delAdapter(id){
  if(!confirm('确认删除该适配？')) return;
  try{ await api('/api/adapters/'+id,{method:'DELETE'}); toast('已删除'); pgAdapters(); }catch(e){ toast(e.message,true); }
}

/* ---------- OLT 管理 ---------- */
async function pgOlt(){
  const c = $('#page-container'); c.innerHTML='<div class="card">加载中…</div>';
  try{
    const list = await api('/api/olt');
    const rows = list.map(o=>`<tr>
      <td>${esc(o.name)}</td><td class="mono">${esc(o.host)}:${o.port}</td><td>${esc(o.proto)}</td>
      <td>${statusBadge(o.status)}</td>
      <td class="row" style="gap:6px">
        <button class="btn sm" onclick="testOlt(${o.id})">测试连接</button>
        <button class="btn sm danger" onclick="delOlt(${o.id})">删除</button>
      </td></tr>`).join('');
    c.innerHTML = `
    <div class="card">
      <div class="row between"><h3>OLT 列表 · ${list.length} 台</h3></div>
      <div class="sub">首版聚焦 TR069 主链路，OLT 交互已具备连接管理、注册命令预览与状态采集接口。</div>
      <table><thead><tr><th>名称</th><th>地址</th><th>协议</th><th>状态</th><th>操作</th></tr></thead><tbody>${rows||'<tr><td colspan=5 style="color:var(--muted)">暂无 OLT</td></tr>'}</tbody></table>
    </div>
    <div class="grid c2" style="grid-template-columns:1fr 1fr;margin-top:16px">
      <div class="card"><h3>添加 OLT</h3>
        <div class="form-row two"><div class="field2"><label>名称</label><input id="o-name" placeholder="OLT-1"></div>
          <div class="field2"><label>地址</label><input id="o-host" placeholder="10.11.104.2"></div></div>
        <div class="form-row"><div class="field2"><label>端口</label><input id="o-port" type="number" value="23"></div>
          <div class="field2"><label>协议</label><select id="o-proto"><option value="telnet">telnet</option><option value="ssh">ssh</option></select></div>
          <div class="field2"><label>账号</label><input id="o-user" value="root"></div></div>
        <div class="field2"><label>密码</label><input id="o-pass" type="password" value="admin"></div>
        <button class="btn primary" id="btn-add-olt" style="margin-top:12px">添加</button>
      </div>
      <div class="card"><h3>注册命令预览（dry-run）</h3>
        <div class="form-row two"><div class="field2"><label>ONT SN</label><input id="r-sn" placeholder="485754431234ABCD"></div>
          <div class="field2"><label>PON 口</label><input id="r-port" value="1"></div></div>
        <div class="form-row"><div class="field2"><label>Frame</label><input id="r-frame" value="0"></div>
          <div class="field2"><label>Slot</label><input id="r-slot" value="1"></div>
          <div class="field2"><label>VLAN</label><input id="r-vlan" value="41"></div></div>
        <button class="btn" id="btn-preview">生成华为 CLI 命令</button>
        <div id="olt-out" style="margin-top:12px"></div>
      </div>
    </div>`;
    $('#btn-add-olt').onclick = async ()=>{
      try{ await api('/api/olt',{method:'POST',body:{name:$('#o-name').value,host:$('#o-host').value,
        port:+$('#o-port').value,proto:$('#o-proto').value,username:$('#o-user').value,password:$('#o-pass').value}});
        toast('OLT 已添加'); pgOlt(); }catch(e){ toast(e.message,true); }
    };
    $('#btn-preview').onclick = async ()=>{
      try{ const r = await api('/api/olt/register/preview',{method:'POST',body:{
        sn:$('#r-sn').value, frame:+$('#r-frame').value, slot:+$('#r-slot').value,
        port:+$('#r-port').value, user_vlan:+$('#r-vlan').value, svlan:+$('#r-vlan').value}});
        $('#olt-out').innerHTML = `<pre>${esc(r.commands.join('\n'))}</pre>`;
      }catch(e){ toast(e.message,true); }
    };
  }catch(e){ c.innerHTML=`<div class="card" style="color:var(--danger)">${esc(e.message)}</div>`; }
}
function statusBadge(s){ return s==='online'?'<span class="badge ok">在线</span>':(s==='offline'?'<span class="badge danger">离线</span>':'<span class="badge ghost">未知</span>'); }
async function testOlt(id){ try{ const r=await api(`/api/olt/${id}/test`,{method:'POST'}); toast(r.ok?`连接成功 (${r.latency_ms||'-'}ms)`:r.detail, !r.ok);}catch(e){toast(e.message,true);} }
async function delOlt(id){ if(!confirm('删除该 OLT？'))return; try{await api('/api/olt/'+id,{method:'DELETE'});toast('已删除');pgOlt();}catch(e){toast(e.message,true);} }

/* ---------- 系统 ---------- */
async function pgSystem(){
  const c = $('#page-container'); c.innerHTML='<div class="card">加载中…</div>';
  try{
    const [info, logs] = await Promise.all([api('/api/system/info'), api('/api/audit?limit=40')]);
    const logRows = logs.map(l=>`<tr><td class="mono">${new Date(l.ts*1000).toLocaleString()}</td><td>${esc(l.user)}</td><td>${esc(l.action)}</td><td class="mono" style="font-size:12px">${esc(l.detail)}</td></tr>`).join('');
    c.innerHTML = `
    <div class="grid c2" style="grid-template-columns:1fr 1fr">
      <div class="card"><h3>系统信息</h3>
        <div class="ev">产品：${esc(info.app)}</div><div class="ev">版本：${esc(info.version)}</div>
        <div class="ev">运行模式：<span class="pill">${esc(info.run_mode)}</span></div>
        <div class="ev">CWMP 端口：${info.acs_cwmp_port}</div>
        <div class="sec-title">修改密码</div>
        <div class="field2" style="margin-bottom:10px"><label>原密码</label><input id="p-old" type="password"></div>
        <div class="field2" style="margin-bottom:10px"><label>新密码</label><input id="p-new" type="password"></div>
        <button class="btn primary" id="btn-chpass">修改密码</button>
      </div>
      <div class="card"><h3>操作日志（最近 40 条）</h3>
        <table><thead><tr><th>时间</th><th>用户</th><th>动作</th><th>详情</th></tr></thead><tbody>${logRows||'<tr><td colspan=4 style="color:var(--muted)">暂无日志</td></tr>'}</tbody></table>
      </div>
    </div>`;
    $('#btn-chpass').onclick = async ()=>{
      try{ await api('/api/change_password',{method:'POST',body:{old_password:$('#p-old').value,new_password:$('#p-new').value}});
        toast('密码已修改'); }catch(e){ toast(e.message,true); }
    };
  }catch(e){ c.innerHTML=`<div class="card" style="color:var(--danger)">${esc(e.message)}</div>`; }
}

/* ---------- 启动 ---------- */
(async function init(){
  if(TOKEN){
    try{ const u = await api('/api/me'); bootApp(u); return; }catch(e){}
  }
  $('#login-view').classList.remove('hidden');
})();
