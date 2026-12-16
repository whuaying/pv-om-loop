/* 沙戈荒光伏智能巡检闭环演示系统前端（原生 JS，无外部依赖） */
const App = {
  state: null,
  view: "overview",
  selectedWO: null,
  selectedDefect: null,
  timer: null,
  runId: 0,
  auto: false,
  autoStep: "",
  autoPaused: false,
  autoSkip: false,
  toastTimer: null,
  gisLayers: { terrain: true, roads: true, heat: true, route: true, devices: true, fence: false },

  async init() {
    this.display(localStorage.getItem("pvom-display")||"standard");
    this.bindNav();
    await this.refresh();
    if(!this.offline)Pilot.flush();
    setInterval(() => this.refresh(true), 1500);
  },

  display(mode){
    document.documentElement.dataset.mode=mode;
    localStorage.setItem("pvom-display",mode);
  },

  bindNav() {
    document.addEventListener("keydown",e=>{
      if(e.key==="Escape"&&this.bigMap)this.toggleMap();
      if(e.key==="Escape") document.querySelectorAll("details.menu[open]").forEach(x=>x.open=false);
    });
    document.addEventListener("click",e=>{
      document.querySelectorAll("details.menu[open]").forEach(x=>{if(!x.contains(e.target))x.open=false});
    });
    document.addEventListener("click", (e) => {
      const nav = e.target.closest("[data-view]");
      if (nav) this.setView(nav.dataset.view);
    });
  },

  setView(view) {
    if(view==="cleaning")Cleaning.load();
    if(view==="decision")Decision.load();
    if(view==="assets")Assets.start();
    this.bigMap=false;this.view = view;
    this.render();
  },

  async refresh(silent = false) {
    try {
      const serial=this.serial=(this.serial||0)+1;
      const res = await fetch("/api/state", { cache:"no-store",headers:this.etag?{"If-None-Match":this.etag}:{} });
      if(serial!==this.serial)return;
      if(res.status===401||res.status===403){this.state=null;document.getElementById("app").textContent="请重新登录";return}
      if(res.status===304&&!this.offline){if(!silent)this.render();return}
      this.etag=res.headers.get("ETag");
      const json = await res.json();
      if (json.code !== 0) throw new Error(json.message || "接口异常");
      if(serial!==this.serial)return;
      if(this.offline){Pilot.flush();this.offline=false;this.render()}
      this.offline=false;
      this.state = json.data;
      try{localStorage.setItem("pvom-snapshot",JSON.stringify({time:new Date().toLocaleString(),data:this.state}))}catch{}
      if(!findId(this.state.workOrders,this.selectedWO))this.selectedWO=null;
      if(!findId(this.state.defects,this.selectedDefect))this.selectedDefect=null;
      if (!this.selectedWO && this.state.workOrders.length) {
        this.selectedWO = this.state.workOrders[0].id;
      }
      if (!this.selectedDefect && this.state.defects.length) {
        this.selectedDefect = this.state.defects[0].id;
      }
      if(!silent||!document.querySelector("main"))this.render();
      else if(this.view==="cleaning")Cleaning.update();
      else if(this.view==="value")return;
      else if(this.view==="lab" && !document.activeElement.matches("input,select")){
        const mw=document.querySelector('input[name="mw"]');
        if(mw&&Lab.values.mw==null)mw.value=this.state.kpi.capacityMw;
        const comparison=document.querySelector("#comparison");
        if(comparison&&this.planKey!==JSON.stringify([this.state.kpi.capacityMw,this.state.scenario])){
          this.planKey=JSON.stringify([this.state.kpi.capacityMw,this.state.scenario]);
          comparison.innerHTML=Lab.results();
        }
      }
      else if(!["lab","pilot","assets"].includes(this.view)){
        const main=document.querySelector("main");
        const fresh=this.renderView();
        if(this.previousHTML!==fresh){
          const focus=document.activeElement;
          const focusIndex=main.contains(focus)?Array.from(main.querySelectorAll("button,select,summary")).indexOf(focus):-1;
          const open=Array.from(main.querySelectorAll("details")).map(d=>d.open);
          const offsets=Array.from(main.querySelectorAll(".table-wrap,.list,.integration-log-list,.map-scroll")).map(d=>[d.scrollLeft,d.scrollTop]);
          const top=main.scrollTop,phone=main.querySelector(".phone-body")?.scrollTop;
          main.innerHTML=fresh;
          main.querySelectorAll("details").forEach((d,i)=>{if(open[i]!=null)d.open=open[i]});
          main.querySelectorAll(".table-wrap,.list,.integration-log-list,.map-scroll").forEach((d,i)=>{if(offsets[i])d.scrollTo(...offsets[i])});
          this.previousHTML=fresh;
          if(focusIndex>=0){
            const next=main.querySelectorAll("button,select,summary")[focusIndex];
            if(next&&next.textContent===focus.textContent&&next.getAttribute("onclick")===focus.getAttribute("onclick")) next.focus({preventScroll:true});
          }
          main.scrollTop=top;
          if(phone&&main.querySelector(".phone-body"))main.querySelector(".phone-body").scrollTop=phone;
        }
      }
    } catch (err) {
      this.etag=null;
      if(!this.offline){
        this.offline=true;
        const cached=JSON.parse(localStorage.getItem("pvom-snapshot")||"null");
        if(cached){this.state=cached.data;this.lastSeen=cached.time;this.view="mobile";this.render()}
      }
      if (!silent) this.toast("服务连接失败：" + err.message);
    }
  },

  async api(path, options = {}) {
    const res = await fetch(path, {
      method: options.method || "POST",
      headers: { "Content-Type": "application/json" },
      body: options.body ? JSON.stringify(options.body) : "{}",
    });
    const json = await res.json();
    if (json.code !== 0) throw new Error(json.message || "操作失败");
    await this.refresh();
    return json.data;
  },

  toast(text) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = text;
    el.classList.add("show");
    clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  },

  esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (m) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[m]));
  },

  fmt(n, digits = 1) {
    return Number(n || 0).toLocaleString("zh-CN", { maximumFractionDigits: digits, minimumFractionDigits: digits });
  },

  arrayCode(target) {
    const m = String(target || "").match(/A\d{2}/);
    return m ? m[0] : Assets.target()?.arrayId;
  },

  median(values) {
    const a = values.slice().sort((x, y) => x - y);
    const mid = Math.floor(a.length / 2);
    return a.length % 2 ? a[mid] : (a[mid - 1] + a[mid]) / 2;
  },

  cv(strings) {
    if (!strings.length) return 0;
    const avg = strings.reduce((s, x) => s + x.current, 0) / strings.length;
    const variance = strings.reduce((s, x) => s + Math.pow(x.current - avg, 2), 0) / Math.max(1, strings.length - 1);
    return avg ? Math.sqrt(variance) / avg * 100 : 0;
  },

  statusBadge(status) {
    const map = {
      "已完成":"green","已送达":"green","重要":"yellow","warning":"yellow","活动": "red", "紧急": "red", "fault": "red", "待复核": "yellow", "处理中": "yellow",
      "飞行中": "blue", "执行中": "blue", "排队中": "gray", "待确认": "yellow",
      "已关闭": "green", "completed": "green", "已转工单": "blue", "已确认": "blue",
      "待派发": "gray", "待接单": "yellow", "已接单": "blue", "已到达": "blue", "正常": "green",
      "失败": "red", "待重试": "yellow", "需返工": "red", "模拟故障": "red", "已恢复": "green",
    };
    return `<span class="badge ${map[status] || "gray"}">${this.esc(status)}</span>`;
  },

  render() {
    if (!this.state) return;
    const app = document.getElementById("app");
    const same=app.dataset.page===this.view;
    const scroll=same?app.querySelector("main")?.scrollTop:0;
    const phone=same?app.querySelector(".phone-body")?.scrollTop:0;
    const left=app.querySelector("nav")?.scrollLeft||0;
    app.dataset.page=this.view;
    this.previousHTML=null;
    app.innerHTML = `
      ${this.topbar()}
      <main class="main">${this.renderView()}</main>
    `;
    app.querySelector("main").scrollTop=scroll||0;
    app.querySelector("nav").scrollLeft=left;
    if(phone && app.querySelector(".phone-body"))app.querySelector(".phone-body").scrollTop=phone;
  },

  topbar() {
    const groups=[
      ["运行总览",{overview:"运行总览"}],
      ["巡检作业",{gis:"GIS 孪生",monitor:"组串监测",missions:"巡检任务"}],
      ["诊断与工单",{ai:"AI 诊断",orders:"工单中心",mobile:"移动运维"}],
      ["分析决策",{decision:"智能巡检决策",cleaning:"积灰清洗决策",value:"降本增效驾驶舱",lab:"调度测算",report:"分析报告"}],
      ["系统管理",{assets:"设备台账",pilot:"数据接入",integrations:"系统集成",console:"演示控制台"}]
    ];
    const links=items=>Object.entries(items).map(([id,label])=>`<button data-view="${id}" class="${this.view===id?"active":""}">${label}</button>`).join("");
    const current=groups.find(([,items])=>items[this.view]);
    return `<header class="topbar">
      <button class="brand" data-view="overview"><span class="brand-logo"></span>沙戈荒光伏巡检</button>
      <nav class="nav">${groups.map(([name,items],i)=>i?`<details class="menu"><summary class="${items[this.view]?"active":""}">${name}</summary><div>${links(items)}</div></details>`:links(items)).join("")}</nav>
      <details class="menu compact"><summary>☰ 菜单</summary><div>${groups.map(([name,items])=>links(items)).join("")}</div></details>
      <div class="top-status"><span class="live-dot"></span>${this.offline?"离线 · "+this.esc(this.lastSeen):"模拟运行"}
      ${this.auto?`<button class="btn sm" onclick="App.toggleAutoPause()">${this.autoPaused?"继续":"暂停"}</button><button class="btn sm" onclick="App.stopAuto()">终止</button>`:""}</div>
      <select aria-label="显示模式" onchange="App.display(this.value)">${Object.entries({standard:"标准",large:"大字",show:"路演",night:"夜间"}).map(([id,t])=>`<option value="${id}" ${document.documentElement.dataset.mode===id?"selected":""}>${t}</option>`).join("")}</select>
    </header>${this.view==="overview"?"":`<div class="crumb"><button data-view="overview">运行总览</button> / ${current[0]} / ${current[1][this.view]}</div>`}`;
  },

  renderView() {
    switch (this.view) {
      case "assets": return Assets.view();
      case "decision": return Decision.view();
      case "cleaning": return Cleaning.view();
      case "value": return ValueLab.view();
      case "lab": return Lab.view();
      case "pilot": return Pilot.view();
      case "gis": return this.gisView();
      case "monitor": return this.monitorView();
      case "missions": return this.missionsView();
      case "ai": return this.aiView();
      case "orders": return this.ordersView();
      case "mobile": return this.mobileView();
      case "integrations": return this.integrationsView();
      case "report": return this.reportView();
      case "console": return this.consoleView();
      default: return this.overviewView();
    }
  },

  kpiCard(label, value, unit, sub, cls = "") {
    return `<div class="card kpi"><div class="label">${label}</div><div class="value ${cls}">${value}<span class="unit">${unit}</span></div><div class="sub">${sub}</div></div>`;
  },

  overviewView() {
    const {kpi:k,arrays,strings,alarms,workOrders,events,missions}=this.state;
    const active=alarms.filter(a=>["活动","处理中"].includes(a.status))
      .sort((a,b)=>Number(b.level==="紧急")-Number(a.level==="紧急"));
    const urgent=active.filter(a=>a.level==="紧急").length;
    const levels=[...new Set(active.map(a=>a.level))].map(level=>this.esc(level)+" "+active.filter(a=>a.level===level).length+" 条").join(" · ");
    const open=workOrders.filter(o=>o.status!=="已关闭");
    const running=missions.filter(m=>["飞行中","执行中"].includes(m.status));
    const stats=[
      ["活动告警",active.length,"条",levels||"暂无未关闭告警","M12 3 2 20h20ZM12 9v4M12 16v.3"],
      ["待处置工单",open.length,"单",`现场处理中 ${open.filter(o=>o.status==="处理中").length} 单`,"M8 5H5v16h14V5h-3M9 3h6v4H9ZM9 12h6M9 16h4"],
      ["估算日损失",this.fmt(k.estimatedLossKwh),"kWh",`预计日恢复 ${this.fmt(k.recoveredKwh)} kWh`,"M3 5l7 7 4-4 7 8M15 16h6v-6"],
      ["今日发电",this.fmt(k.todayGenerationMwh),"MWh",`当前性能比 ${this.fmt(k.pr)}%`,"M14 2 4 14h7l-1 8 10-13h-7Z"]
    ];
    return `<div class="page-head"><div><h2>基地运行总览 <button class="flat asset-notice" data-view="assets">${this.esc(this.state.assetBook?.notice||"模拟台账，现场映射待确认")} ↗</button></h2><p>光伏装机 ${k.capacityMw} MW　·　${arrays.length} 个方阵　·　${strings.length} 路组串　·　目标巡检周期 ${k.targetCycleDays} 天</p></div>
      <div class="actions"><button class="btn" data-view="decision">智能巡检决策</button><details class="menu"><summary class="btn">演示工具</summary><div>
      <button onclick="App.trigger('fuse')">注入组串故障</button><button onclick="App.trigger('dust')">注入沙尘积灰</button><button data-view="console">自动巡演</button></div></details>
      <button class="btn primary" data-view="orders" onclick="App.orderFilter='';App.selectedWO=App.state.workOrders.find(o=>o.status!=='已关闭')?.id">${open.length?"查看待办工单":"进入工单中心"}　→</button></div></div>
      <div class="grid summary">${stats.map(([name,value,unit,sub,path],i)=>`<div class="card kpi"><span class="symbol"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg></span><div class="label">${name}</div><div class="value ${!i&&urgent?"down":""}">${value}<span class="unit">${unit}</span></div><div class="sub">${sub}</div></div>`).join("")}</div>
      <div class="grid board mt12"><section class="card"><h3>方阵运行状态<span class="legend">${["normal","warning","fault"].map((v,i)=>`<span class="${v}">${["正常","预警","故障"][i]} ${arrays.filter(a=>a.status===v).length}</span>`).join("")}</span></h3>
      <div class="zones">${arrays.map(a=>`<button class="zone ${a.status}" onclick="App.openZone('${a.id}')"><b>${this.esc(a.code)}</b><span>${a.stringCount} 串 · ${a.status==="fault"?"故障":a.status==="warning"?"预警":"正常"}</span><div>${strings.filter(x=>x.arrayId===a.id).map(x=>`<i title="${x.id}" class="${x.status}"></i>`).join("")}</div></button>`).join("")}</div>
      <div class="mapfoot"><span>${this.esc(strings.filter(x=>x.status==="fault").map(x=>x.id).join("、")||"无故障组串")}　·　${running.length} 项任务执行中</span><button class="flat" data-view="gis">GIS 定位 ↗</button></div></section>
      <section class="card"><h3>优先处理<span class="tag">按紧急程度排序</span></h3>
      ${active.map(a=>{
        const w=open.find(o=>o.alarmId===a.id),d=this.state.defects.find(x=>x.alarmId===a.id);
        return `<div class="alert"><div class="spread"><span class="badge ${a.level==="紧急"?"red":"yellow"}">${this.esc(a.level)} · ${this.esc(w?.status||a.status)}</span><time>${this.esc(a.ts)}</time></div>
        <b>${this.esc(a.title)}</b><p>${this.esc(a.location)}</p>
        ${a.scenario==="fuse"&&a.detail?`<div class="current-proof">${this.esc(a.detail)}</div>`:""}
        ${w?`<div class="list-meta">工单 ${this.esc(w.code)} · 创建于 <time class="created">${this.esc(w.ts)}</time></div>`:""}
        <button class="btn sm" onclick="App.followAlarm('${a.id}')">${w?"查看处理进度":d?"查看诊断":"查看巡检任务"}　→</button></div>`
      }).join("")||'<div class="empty">当前无活动告警</div>'}</section></div>
      <section class="card mt12 recent"><h3>最近动态<span class="tag">${this.fmt(k.panelCount,0)} 块组件 · 风电 ${k.windMw} MW</span></h3>
      <div class="list">${events.slice(-8).reverse().map(e=>`<div class="event"><time>${this.esc(e.ts)}</time><span class="badge blue">${({alarm:"告警",order:"工单",mission:"任务",defect:"缺陷"})[e.type]||"系统"}</span>${this.esc(e.text)}</div>`).join("")}</div></section>`;
  },

  followAlarm(id){
    const w=this.state.workOrders.find(o=>o.alarmId===id);
    const d=this.state.defects.find(x=>x.alarmId===id);
    this.orderFilter="";
    this.selectedWO=w?.id;
    this.selectedDefect=d?.id;
    this.setView(w?"orders":d?"ai":"missions");
  },

  openZone(id){
    this.zone=id;
    this.setView("monitor");
  },

  monitorView() {
    const arrayId = this.zone || Assets.target()?.arrayId || this.state.arrays[0].id;
    const strings = this.state.strings.filter(s => s.arrayId === arrayId);
    const target = strings.find(s=>s.status==="fault")||strings.find(s=>s.id===this.state.assetBook?.target)||strings[0];
    if(!target)return '<div class="empty">当前方阵暂无数据</div>';
    const group = strings.filter(s=>s.inverter===target.inverter&&s.mppt===target.mppt);
    const med = this.median(group.map(s=>s.current));
    const cv = this.cv(group);
    return `
      <div class="page-head">
        <div><h2>组串级发电监测 · ${arrayId}</h2><p>${this.esc(target.deviceCode)} · ${this.esc(this.state.assetBook?.notice)}</p></div>
        <div class="actions">
          <select aria-label="选择方阵" onchange="App.openZone(this.value)">${this.state.arrays.map(a=>`<option ${a.id===arrayId?"selected":""}>${a.id}</option>`).join("")}</select>
          <button class="btn" onclick="App.zone=Assets.target()?.arrayId;App.trigger('fuse')">注入 ${this.state.assetBook?.target||'组串'} 故障</button>
          <button class="btn primary" onclick="App.createMission('inspect','${arrayId}')">派无人机复核</button>
        </div>
      </div>
      <div class="grid kpi-grid">
        ${this.kpiCard("同类电流中位数", group.length>1?this.fmt(med,2):"—", "A", target.inverter+" · "+target.mppt+" · "+group.length+" 路")}
        ${this.kpiCard("电流离散率", group.length>1?this.fmt(cv, 1):"—", "%", group.length<2?"无同组对照":cv > 20 ? "超过20%，需排查" : cv > 10 ? "处于关注区间" : "一致性正常", cv > 10 ? "down" : "up")}
        ${this.kpiCard(target.code+" 电流", this.fmt(target?.current, 2), "A", `电压 ${this.fmt(target?.voltage, 0)} V`, target?.status === "fault" ? "down" : "")}
        ${this.kpiCard(target.code+" 温度", this.fmt(target?.temperature, 1), "℃", "异常时伴随热斑风险", target?.status === "fault" ? "warn-text" : "")}
        ${this.kpiCard("估算日损失", this.fmt(this.state.kpi.estimatedLossKwh), "kWh", "场景预设 · 全站合计")}
        ${this.kpiCard("模拟状态", target.status==="fault"?"异常":target.status==="warning"?"预警":"正常", "", "规则引擎每3秒计算")}
      </div>
      ${this.state.currentEvidence?.deviceCode===target.deviceCode&&this.state.currentEvidence?`<div class="current-proof">实时采样 · ${this.esc(this.state.currentEvidence.detail)}</div>`:""}
      <div class="grid two-col mt12">
        <div class="card">
          <h3>${strings.length} 路组串实时电流 <span class="tag">单位 A</span></h3>
          ${this.currentBars(strings)}
        </div>
        <div class="card">
          <h3>${target.code} 电流趋势</h3>
          ${target.id===this.state.assetBook?.target?this.trendChart(target):'<div class="empty">该组串暂无历史采样</div>'}
        </div>
      </div>
      <div class="card mt12">
        <h3>组串明细</h3>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>组串</th><th>MPPT</th><th>电流(A)</th><th>电压(V)</th><th>功率(kW)</th><th>温度(℃)</th><th>状态</th></tr></thead>
          <tbody>
            ${strings.map(s => `<tr class="${s.status}">
              <td><b>${s.code}</b><div class="list-meta">${s.id}</div></td><td>${s.mppt}</td>
              <td>${this.fmt(s.current, 2)}</td><td>${this.fmt(s.voltage, 1)}</td><td>${this.fmt(s.power, 2)}</td>
              <td>${this.fmt(s.temperature, 1)}</td><td>${this.statusBadge(s.status === "fault" ? "fault" : s.status === "warning" ? "处理中" : "正常")}</td>
            </tr>`).join("")}
          </tbody>
        </table></div>
      </div>`;
  },

  currentBars(strings) {
    const max = Math.max(...strings.map(s => s.current), 9);
    return `<div class="bars">${strings.map(s => `
      <div class="bar-col">
        <div class="bar ${s.status}" style="height:${Math.max(8, s.current / max * 190)}px" title="${s.id} ${s.current}A"></div>
        <span class="bar-label">${s.code}</span>
      </div>`).join("")}</div>`;
  },

  trendChart(target) {
    const w = 520, h = 210, pad = 40;
    const fault = target?.status === "fault";
    const history=this.state.history || [];
    const pts=history.map((v,i)=>[pad+i*(w-pad*2)/Math.max(1,history.length-1),h-pad-v.current/10*(h-pad*2)]);
    const path = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    return `<svg class="chart-line" viewBox="0 0 ${w} ${h}">
      ${[0, 2.25, 4.5, 6.75, 9].map(v => {
        const y = h - pad - v / 10 * (h - pad * 2);
        return `<g><line x1="${pad}" y1="${y}" x2="${w-pad}" y2="${y}" stroke="rgba(91,169,255,.12)"/><text x="4" y="${y+4}" fill="#7896b5" font-size="14">${v}</text></g>`;
      }).join("")}
      <path d="${path}" fill="none" stroke="${fault ? "#ff5c7a" : "#35e0ff"}" stroke-width="3"/>
      ${pts.slice(-1).map(p => `<circle cx="${p[0]}" cy="${p[1]}" r="5" fill="${fault ? "#ff5c7a" : "#35e0ff"}"/>`).join("")}
    </svg>`;
  },

  missionsView() {
    return `
      <div class="page-head">
        <div><h2>无人机 / 机器人任务中心</h2><p>自动机巢、航线规划、巡检进度、复飞验证</p></div>
        <div class="actions">
          <button class="btn primary" onclick="App.createMission('inspect',Assets.target()?.arrayId)">${Assets.target()?.arrayId} 故障复核飞行</button>
          <button class="btn" onclick="App.createMission('inspect','A05-A06')">积灰普查飞行</button>
        </div>
      </div>
      <div class="grid two-col">
        <div class="card">
          <h3>任务列表</h3>
          <div class="list">
            ${this.state.missions.length ? this.state.missions.map(m => `
              <div class="list-item">
                <div class="list-title"><span>${m.id} · ${this.esc(m.target)}</span>${this.statusBadge(m.status==="completed"?"已完成":m.status)}</div>
                <div class="list-meta">${this.esc(m.drone)} · ${m.ts}</div>
                <div class="mt12" style="height:8px;border-radius:99px;background:var(--line);overflow:hidden">
                  <div style="width:${m.progress}%;height:100%;background:linear-gradient(90deg,var(--cyan),var(--green));border-radius:99px"></div>
                </div>
                <div class="list-meta mt12">${this.esc(m.result || "任务执行中，实时回传位置与采集状态...")}</div>
              </div>`).join("") : `<div class="empty">暂无任务</div>`}
          </div>
        </div>
        <div class="card">
          <h3>装备编组</h3>
          ${[
            ...[1,2].map(n=>{
              const task=this.state.missions.find(m=>m.drone.startsWith(n+"号机巢")&&m.status==="飞行中");
              return ["0"+n+"号自动机巢",n===1?"A01 方阵西侧":"A03-A06 中部",task?task.target+" · "+Math.round(task.progress)+"%":"待命",task?"blue":"green"];
            }),
            ["履带式清洁机器人", "A05 清洁通道", "按清洁工单调度", "yellow"],
            ["升压站巡检机器人", "330kV 汇集站", "定点值守", "green"],
          ].map(x => `<div class="list-item"><div class="list-title"><span>${x[0]}</span>${this.statusBadge(x[2].split(" ")[0])}</div><div class="list-meta">${x[1]} · ${x[2]}</div></div>`).join("")}
          <div class="note mt12">轨道机器人仅用于升压站、GIS室等固定设备区；光伏大场区以无人机广覆盖和地面装备定点复核为主，避免全场铺轨和软沙区通过性风险。</div>
        </div>
      </div>`;
  },

  aiView() {
    const d = this.selectedDefect ? findId(this.state.defects, this.selectedDefect) : this.state.defects[0];
    return `
      <div class="page-head">
        <div><h2>AI 缺陷诊断与组件定位</h2><p>诊断依据以归档证据为准</p></div>
        <div class="actions">
          <button class="btn warn" onclick="App.trigger('fuse')">注入断路样本</button>
          <button class="btn" onclick="App.trigger('dust')">注入积灰样本</button>
        </div>
      </div>
      ${d ? `
      <div class="grid ai-layout">
        <div class="card">
          <h3>${this.esc(d.type)} <span class="tag">${d.location}</span></h3>
          <div class="evidence">
            ${(d.fusion ? d.fusion.used.includes('visible') : !d.zone) ? `<div class="evidence-box"><div class="cap">可见光影像（模拟）</div><div class="visual ${d.thermalKind === "dust" ? "visible-pv" : "visible-pv"}">${d.thermalKind === "dust" ? '<div class="dust-layer"></div>' : ""}<div class="scan-line"></div></div></div>` : ''}
            ${(d.fusion ? d.fusion.used.includes('thermal') : !d.zone) ? `<div class="evidence-box"><div class="cap">红外热成像（模拟）</div><div class="visual thermal-pv">${d.thermalKind === "fuse" ? '<div class="hotspot"></div>' : '<div class="dust-layer"></div>'}<div class="scan-line"></div></div></div>` : ''}
          </div>
          <div class="grid two-col mt12">
            <div>
              <h3>IV 曲线特征</h3>
              ${d.ivCurve?.length ? this.ivChart(d.ivCurve) : '本次未采用'}
            </div>
            <div>
              <h3>归档结论</h3>
              <div class="ai-score">

                <div><b>${this.esc(d.type)}</b><div class="note mt12">${this.esc(d.summary)}</div></div>
              </div>
              <div class="kv mt12">
                <div class="k">定位</div><div>${this.esc(d.location)}</div>
                ${d.deviceCode?`<div class="k">设备编码</div><div>${this.esc(d.deviceCode)}</div>`:""}
                <div class="k">日损失</div><div class="warn-text">约 ${d.lossKwhPerDay} kWh/日</div>
                <div class="k">建议</div><div>${this.esc(d.recommendation)}</div>
              </div>
              <button class="btn success mt12" ${d.status === "已转工单" || d.status === "已关闭" ? "disabled" : ""} onclick="App.confirmDefect('${d.id}')">
                ${d.workOrderId ? "已生成工单" : "确认并生成工单"}
              </button>
            </div>
          </div>
        </div>
        <div class="card">
          <h3>缺陷队列</h3>
          <div class="list">
            ${this.state.defects.map(x => `
              <div class="list-item ${x.id === d.id ? "selected" : ""}" onclick="App.selectDefect('${x.id}')">
                <div class="list-title"><span>${this.esc(x.type)}</span>${this.statusBadge(x.status)}</div>
                <div class="list-meta">${x.location}<br>${x.ts}</div>
              </div>`).join("")}
          </div>
        </div>
      </div>` : `<div class="card"><div class="empty">暂无 AI 缺陷。请先注入故障并执行无人机复核。<br><br>
        <button class="btn warn" onclick="App.trigger('fuse')">注入组串故障</button>
        <button class="btn primary" onclick="App.createMission('inspect',Assets.target()?.arrayId)">执行复核飞行</button>
      </div></div>`}
    `;
  },

  ivChart(curve) {
    if (!curve) return "";
    const w = 360, h = 190, pad = 40;
    const path = curve.map((p, i) => {
      const x = pad + p[0] / 720 * (w - pad * 2);
      const y = h - pad - p[1] / 9 * (h - pad * 2);
      return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:190px">
      <line x1="${pad}" y1="${h-pad}" x2="${w-pad}" y2="${h-pad}" stroke="rgba(91,169,255,.25)"/>
      <line x1="${pad}" y1="${pad}" x2="${pad}" y2="${h-pad}" stroke="rgba(91,169,255,.25)"/>
      <path d="${path}" fill="none" stroke="#ffd166" stroke-width="3"/>
      <text x="${w/2-30}" y="${h-6}" fill="#7896b5" font-size="14">电压 V</text>
      <text x="5" y="20" fill="#7896b5" font-size="14">电流 A</text>
    </svg>`;
  },

  ordersView() {
    const statuses = ["待派发", "待接单", "处理中", "待复核", "已关闭"];
    const filtered=this.state.workOrders.filter(o=>!this.orderFilter||o.status===this.orderFilter);
    const selected=findId(filtered,this.selectedWO)||filtered[0];
    return `
      <div class="page-head">
        <div><h2>工单中心</h2><p>缺陷、备件、人员、处理记录与复飞验证全链路留痕</p></div>
        <div class="actions"><select aria-label="筛选状态" onchange="App.orderFilter=this.value;App.render()"><option value="">全部状态</option>${["待派发","待接单","已接单","已到达","处理中","待复核","已关闭"].map(st=>`<option ${this.orderFilter===st?"selected":""}>${st}</option>`).join("")}</select>
        <button class="btn" onclick="App.listMode=!App.listMode;App.render()">${this.listMode?"看板视图":"列表视图"}</button>
        <button class="btn" onclick="App.selectedWO='${selected?.id||""}';App.setView('mobile')">打开移动运维视图</button></div>
      </div>
      ${selected?`<div class="card sticky-actions"><b>${selected.code} · ${this.esc(selected.title)}</b><div class="actions">${this.orderActions(selected)}</div></div>`:""}
      <div class="kanban ${this.listMode?"linear":""}">
        ${statuses.map(st => {
          const items = filtered.filter(o => o.status === st || (st === "处理中" && ["已接单", "已到达"].includes(o.status)));
          if(!items.length&&(this.orderFilter||this.listMode))return "";
          return `<div class="column"><h4><span>${st}</span><span>${items.length}</span></h4>
            ${items.map(o => this.orderCard(o, selected?.id)).join("") || `<div class="empty">暂无</div>`}
          </div>`;
        }).join("")}
      </div>
      ${selected ? this.orderDetail(selected) : '<div class="empty">没有匹配的工单</div>'}
    `;
  },

  orderCard(o, selectedId) {
    return `<div class="order-card ${o.id === selectedId ? "selected" : ""}" tabindex="0" role="button" onkeydown="if(event.key==='Enter')this.click()" onclick="App.selectWO('${o.id}')">
      <div class="order-title">${this.esc(o.title)}</div>
      <div class="order-meta">${o.code}<br>${this.esc(o.location)}<br>${this.esc(o.assignee || "待分配责任人")} · ${this.esc(o.status)}</div>
    </div>`;
  },

  orderDetail(o) {
    return `<div class="grid detail-grid mt12">
      <div class="card">
        <h3>${o.code} · ${this.esc(o.title)} ${this.statusBadge(o.status)}</h3>
        <div class="kv">
          <div class="k">位置</div><div>${this.esc(o.location)}</div>
          ${o.deviceCode?`<div class="k">设备编码</div><div>${this.esc(o.deviceCode)}</div>`:""}
          <div class="k">责任人</div><div>${this.esc(o.assignee || "待派发")}</div>
          <div class="k">优先级</div><div>${this.esc(o.priority)}</div>
          <div class="k">损失估算</div><div>${o.lossKwhPerDay ? o.lossKwhPerDay + " kWh/日" : "—"}</div>
          <div class="k">处理建议</div><div>${this.esc(o.recommendation)}</div>
          <div class="k">备件/工器具</div><div>${(o.spareParts || []).length ? this.esc(o.spareParts.join("、")) : "派发后自动带出"}</div>
          <div class="k">处理结果</div><div>${o.result ? this.esc(o.result.note) : "尚未提交"}</div>
          ${o.recoveryMetrics ? `<div class="k">处理后指标</div><div>${this.metricsText(o.recoveryMetrics)}</div>` : ""}
          ${o.cleaningEffect ? `<div class="k">清洁效果</div><div>${this.cleaningText(o.cleaningEffect)}</div>` : ""}
          <div class="k">复飞验证</div><div>${o.verifyPassed ? '<span class="badge green">验证通过</span>' : o.status === "处理中" && o.events?.some(e => e.action.includes("不通过")) ? '<span class="badge red">上次复飞未通过，待返工</span>' : o.status === "待复核" ? '<span class="badge yellow">验证中</span>' : "待处理完成后发起"}</div>
        </div>

      </div>
      <div class="card">
        <h3>流转时间线</h3>
        <div class="timeline">
          ${o.events.map(e => `<div class="tl-item"><div class="tl-time">${e.ts}</div><b>${this.esc(e.action)}</b>${e.note ? `<div class="note">${this.esc(e.note)}</div>` : ""}</div>`).join("")}
        </div>
      </div>
    </div>`;
  },

  metricsText(m) {
    if (m.normalizedCurrentBefore !== undefined) return this.cleaningText(m);
    return `电流 ${m.currentBefore}A→${m.currentAfter}A，温度 ${m.temperatureBefore}℃→${m.temperatureAfter}℃`;
  },

  cleaningText(m) {
    if (m.prBefore == null) return `归一化电流 ${Math.round(m.normalizedCurrentBefore*100)}% → ${m.normalizedCurrentAfter == null ? '待复核' : Math.round(m.normalizedCurrentAfter*100)+'%'}`
    return `归一化电流 ${Math.round((m.normalizedCurrentBefore || 0) * 100)}%→${Math.round((m.normalizedCurrentAfter || 0) * 100)}%，PR ${m.prBefore}%→${m.prAfter}%`;
  },

  orderActions(o) {
    const btn = (action, label, cls = "", extra = "") => `<button class="btn sm ${cls}" onclick="App.transition('${o.id}','${action}'${extra ? `, ${extra}` : ""})">${label}</button>`;
    if (o.status === "待派发") return btn("dispatch", "派发给王建国", "primary");
    if (o.status === "待接单") return btn("accept", "人员接单", "primary");
    if (o.status === "已接单") return btn("arrive", "到达现场", "primary");
    if (o.status === "已到达") return btn("process", "开始处理", "warn");
    if (o.status === "处理中") return `
      ${btn("complete", "提交并申请复飞", "success")}
      <details class="menu more"><summary class="btn sm">更多</summary><div>${btn("complete", "模拟复飞不通过", "ghost", "{verifyOutcome:'fail'}")}</div></details>
    `;
    if (o.status === "待复核") return o.verifyPassed?btn("close","验证通过，关闭工单","success"):'<button class="btn" disabled>等待复飞结果</button>';
    return `<span class="badge green">工单已关闭</span>`;
  },

  mobileView() {
    const o = this.selectedWO ? findId(this.state.workOrders, this.selectedWO) : this.state.workOrders[0];
    const stepIndex = { "待派发": 0, "待接单": 1, "已接单": 2, "已到达": 3, "处理中": 4, "待复核": 5, "已关闭": 6 }[o?.status] ?? 0;
    return `
      <div class="page-head"><div><h2>移动端运维视图</h2><p>现场人员按工单导航、处理、拍照、申请复核</p></div></div>
      <div class="mobile-stage">
        <div class="phone">
          <div class="phone-notch"></div>
          <div class="phone-body">
            <div class="phone-title">运维工单</div>
            ${Pilot.queue().length?`<button class="btn" onclick="Pilot.flush()">同步待办 · ${Pilot.queue().length}</button><button class="btn" onclick="if(confirm('放弃首条本机未同步记录？')){localStorage.setItem(Pilot.key,JSON.stringify(Pilot.queue().slice(1)));App.render()}">放弃首条</button>`:""}
            <select style="max-width:100%" onchange="App.selectWO(this.value)">${this.state.workOrders.map(x=>`<option value="${x.id}" ${o?.id===x.id?"selected":""}>${x.code} · ${x.status}</option>`).join("")}</select>
            ${o ? `
              <div class="phone-card">
                <h5>${this.esc(o.title)}</h5>
                <div class="list-meta">${o.code} · ${this.esc(o.priority)} · ${this.esc(o.status)}</div>
                <div class="phone-map mt12">
                  <div class="phone-route"></div>
                  <div class="phone-pin"></div>
                  <div class="phone-nav-chip">${Lab.road===2?"道路中断":`${this.fmt(Lab.route(o.stringId==="A05/A06").distanceM,0)} 米 · 约 ${Lab.route(o.stringId==="A05/A06").etaMin} 分钟`}</div>
                  <button class="btn sm" onclick="App.startNavigation()">场内导航 ↗</button>
                </div>
                <div class="list-meta">${this.esc(o.location)}</div>

              </div>
              <div class="phone-card">
                <details><summary>现场安全与处置建议</summary><p>按现场安全规程执行断电验电等必要确认。${this.esc(o.recommendation)}</p></details>
                <h5>处理步骤</h5>
                ${["派发工单", "人员接单", "到达现场", "开始处理", "现场处理与拍照提交", o.status==="已关闭"?"复飞验收完成":o.verifyPassed?"复飞通过，等待验收":"复飞验证"].map((s, i) => `
                  <div class="step ${i < stepIndex ? "done" : i === stepIndex ? "active" : ""}">
                    <span class="num">${i < stepIndex ? "✓" : i + 1}</span><span>${s}</span><small>${i<stepIndex?"已完成":i===stepIndex?"当前步骤":"待开始"}</small>
                  </div>`).join("")}
                <label class="btn sm">拍照或选图<input hidden type="file" accept="image/*" capture="environment" onchange="Pilot.photo(this.files[0],'${o.id}')"></label>
                ${o.hasPhoto?`<button class="btn sm" onclick="Pilot.show('${o.id}')">查看照片</button>`:""}
                <div class="note">每单保留最新一张，离线时暂存本机</div>
                ${o.recoveryMetrics ? `<div class="phone-metrics">${this.esc(this.metricsText(o.recoveryMetrics))}</div>` : ""}
                <div class="mobile-actions">${this.orderActions(o)}</div>
              </div>
              <div class="phone-card">
                <h5>通知中心</h5>
                ${(this.state.integrationLogs || []).filter(l => l.connector === "message").slice(0, 4).map(l => `
                  <div class="phone-msg"><b>${this.esc(l.action)}</b><span>${this.esc(l.summary)}</span></div>
                `).join("") || `<div class="note">暂无通知</div>`}
              </div>
            ` : `<div class="empty">暂无工单，请先完成 AI 缺陷确认。</div>`}
          </div>
        </div>
        <div class="card">
          <h3>演示操作说明</h3>
          <p class="note">本页与工单中心同步。可按“派发 → 接单 → 到达 → 处理 → 复飞 → 关闭”逐步点击，也可在演示控制台启动自动巡演。</p>
          ${o ? this.orderDetail(o) : ""}
        </div>
      </div>`;
  },

  toggleMap(){this.bigMap=!this.bigMap;this.render()},
  gisView() {
    const g = this.state.gis || {};

    const open=this.state.defects.filter(d=>d.status!=="已关闭");
    const defect = findId(open,this.selectedDefect)||open[0];
    const isDust = defect ? defect.thermalKind==="dust" : this.state.scenario.dust&&!this.state.scenario.fuse;
    const deviceCode = isDust ? "A05-A06 清洁通道 / 组串区" : Assets.target()?.deviceCode||"未映射";
    const nav=Lab.route(isDust);
    const routeText=nav.route;
    const layerNames = {
      terrain: "地形/沙地纹理", roads: "检修道路与线缆", heat: "缺陷热力",
      route: "巡检/导航航线", devices: "机巢/机器人/升压站", fence: "电子围栏/软基区",
    };
    return `
      <div class="page-head">
        <div><h2>GIS 数字孪生与移动导航</h2><p>方阵边界、缺陷坐标、机巢航线、道路软基区和现场导航一张图；当前为离线示意坐标，可替换天地图/Cesium。</p></div>
        <div class="actions">
          <button class="btn warn" onclick="App.trigger('fuse')">注入故障并上图</button>
          <button class="btn primary" onclick="App.createMission('inspect','${isDust?'A05-A06':Assets.target()?.arrayId}')">派发复核航线</button>
        </div>
      </div>
      <div class="grid gis-layout">
        <div class="card gis-map-card ${this.bigMap?"expanded":""}">
          <h3>场区 GIS 态势 <span class="tag">GeoJSON/SVG 示意 · 支持 WMS/3D Tiles 替换</span></h3>
          <button class="btn sm" onclick="App.toggleMap()">${this.bigMap?"退出全屏":"放大地图"}</button><div class="map-scroll">${this.gisMap()}</div>
          <div class="gis-legend">
            <span><i class="lg normal"></i>正常方阵</span>
            <span><i class="lg warning"></i>积灰/预警</span>
            <span><i class="lg fault"></i>断路/热斑</span>
            <span><i class="lg nest"></i>机巢/机器人</span>
            <span><i class="lg soft"></i>软基/围栏风险</span>
          </div>
        </div>
        <div class="grid gis-side">
          <div class="card">
            <h3>移动导航终点</h3><div class="asset-notice">${this.esc(this.state.assetBook?.notice)}</div>
            <div class="nav-route">
              <div class="nav-distance">${nav.distanceM || 1260}<small>m</small></div>
              <div class="note">预计 ${nav.etaMin || 18} 分钟 · 车辆+步行</div>
            </div>
            <div class="kv mt12">
              <div class="k">路线</div><div>${this.esc(routeText)}</div>
              <div class="k">坐标</div><div>CGCS2000 接入后显示真实经纬度</div>
              <div class="k">设备/区域</div><div>${this.esc(deviceCode)}</div>
            </div>
            <button class="btn primary mt12" onclick="App.startNavigation()">推送至移动端导航</button>
          </div>
          <div class="card">
            <h3>图层控制</h3>
            ${Object.keys(layerNames).map(key => `
              <label class="layer-toggle">
                <input type="checkbox" ${this.gisLayers[key] ? "checked" : ""} onchange="App.toggleLayer('${key}')" />
                <span>${layerNames[key]}</span>
              </label>`).join("")}
            <label class="btn sm ghost geo-upload">
              导入 GeoJSON
              <input type="file" accept=".geojson,.json,application/geo+json" onchange="App.uploadGeoJson(event)" />
            </label>
            <div class="note mt12">${g.geoJsonName ? `已导入：${this.esc(g.geoJsonName)}（${g.geoJson?.features?.length || 0} 个要素）` : "支持点、线、面要素，按经纬度包围盒叠加到示意图。"}</div>
          </div>
          <div class="card">
            <h3>复杂地形提示</h3>
            <div class="note">沙漠软基区不建议轨道机器人和重型巡检车直接进入；系统优先使用无人机面覆盖，地面人员按推荐硬化道路到达检修点，清洁机器人仅进入已确认承载通道。</div>
          </div>
        </div>
      </div>`;
  },

  gisMap() {
    const L = this.gisLayers;
    const arrays = this.state.arrays;
    const open=this.state.defects.filter(d=>d.status!=="已关闭");
    const defect = findId(open,this.selectedDefect)||open[0];
    const faultString = this.state.strings.find(s => s.status === "fault");
    const warningString = this.state.strings.find(s => s.status === "warning");
    const defectArrayMatch = String(defect?.arrayId || "").match(/A\d{2}/);
    const targetId = defectArrayMatch?.[0] || faultString?.arrayId || warningString?.arrayId || Assets.target()?.arrayId;
    const target = arrays.find(a => a.id === targetId) || arrays[2];
    const isDust = defect ? defect.thermalKind === "dust" : this.state.scenario?.dust&&!this.state.scenario?.fuse;
    const activeMission = this.state.missions.find(m => ["飞行中", "执行中"].includes(m.status)&&this.arrayCode(m.target)===targetId);
    const p = activeMission ? Math.min(1, activeMission.progress / 100) : 1;
    const sx = 690, sy = 365, tx = target.x + target.w / 2, ty = target.y + target.h / 2;
    const dx = sx + (tx - sx) * p, dy = sy + (ty - sy) * p;
    const heatLabel = isDust?"A05 / A06 积灰":Assets.target()?.moduleLocation||"未映射";
    const labelTextWidth = [...heatLabel].reduce((width, ch) => width + (ch.charCodeAt(0) > 255 ? 11 : 6.4), 0);
    const labelW = Math.min(360, labelTextWidth * 1.32 + 20);
    const labelX = Math.max(10, Math.min(820 - labelW - 10, tx + 72 - labelW / 2));
    const labelY = Math.max(34, ty - 8);
    return `
      <svg class="gis-svg" viewBox="0 0 820 470" preserveAspectRatio="xMidYMid meet">
        <defs>
          <pattern id="gisSand" width="30" height="30" patternUnits="userSpaceOnUse">
            <circle cx="4" cy="5" r="1.1" fill="rgba(255,220,150,.13)"/>
          </pattern>
          <radialGradient id="heatGrad">
            <stop offset="0%" stop-color="rgba(255,92,122,.72)"/>
            <stop offset="55%" stop-color="rgba(255,159,67,.28)"/>
            <stop offset="100%" stop-color="rgba(255,92,122,0)"/>
          </radialGradient>
        </defs>
        <rect width="820" height="470" fill="url(#gisSand)"/>
        ${L.terrain ? `
          <path d="M-20,390 C120,330 210,430 360,372 S650,318 850,382" fill="none" stroke="rgba(214,178,105,.20)" stroke-width="24"/>
          <path d="M-10,92 C150,52 260,128 410,88 S675,42 835,96" fill="none" stroke="rgba(214,178,105,.12)" stroke-width="18"/>
        ` : ""}
        ${L.fence ? `
          <ellipse cx="170" cy="392" rx="118" ry="34" fill="rgba(255,92,122,.08)" stroke="rgba(255,92,122,.45)" stroke-dasharray="8 7"/>
          <text x="92" y="397" fill="#ff9db0" font-size="11">软基/禁入风险区</text>
          <ellipse cx="610" cy="410" rx="130" ry="28" fill="rgba(255,209,102,.07)" stroke="rgba(255,209,102,.35)" stroke-dasharray="7 7"/>
        ` : ""}
        ${L.roads ? `
          <path d="M30,430 C170,390 245,420 350,382 S575,330 790,350" fill="none" stroke="rgba(196,210,225,.34)" stroke-width="7" stroke-linecap="round"/>
          <path d="M30,430 C170,390 245,420 350,382 S575,330 790,350" fill="none" stroke="rgba(255,255,255,.28)" stroke-width="2" stroke-dasharray="10 10"/>
          <path d="M382,70 L382,430" stroke="rgba(53,224,255,.18)" stroke-width="2" stroke-dasharray="5 8"/>
        ` : ""}
        ${arrays.map(a => `
          <g onclick="App.openZone('${a.id}')" style="cursor:pointer">
            <rect x="${a.x}" y="${a.y}" width="${a.w}" height="${a.h}" rx="10"
              fill="${a.status === 'fault' ? 'rgba(255,92,122,.13)' : a.status === 'warning' ? 'rgba(255,209,102,.11)' : 'rgba(59,130,246,.12)'}"
              stroke="${a.status === 'fault' ? 'rgba(255,92,122,.75)' : a.status === 'warning' ? 'rgba(255,209,102,.65)' : 'rgba(91,169,255,.42)'}"/>
            <text x="${a.x + 12}" y="${a.y + 24}" fill="#e8f3ff" font-size="15" font-weight="800">${a.code}</text>
            <text x="${a.x + 12}" y="${a.y + 42}" fill="#89a7c7" font-size="14">${a.stringCount} 串 · ${a.status === "fault" ? "故障" : a.status === "warning" ? "预警" : "正常"}</text>
            ${Array.from({ length: 5 }).map((_, r) => Array.from({ length: 3 }).map((__, c) => `
              <rect x="${a.x + 14 + c * 62}" y="${a.y + 56 + r * 14}" width="49" height="8" rx="1.5"
                fill="${a.id === targetId && a.status === "fault" && r === 2 && c === 1 ? "rgba(255,92,122,.92)" : "rgba(125,190,255,.28)"}"/>
            `).join("")).join("")}
          </g>`).join("")}
        ${this.geoJsonOverlay()}
        ${L.route && Lab.road!==2 ? `<polyline points="110,425 ${Lab.road===1?"28,408 28,55 532,55":"288,370 532,370"} 532,${ty} ${tx},${ty}" fill="none" stroke="#ffd166" stroke-dasharray="7 5" stroke-width="3"/>`:""}
        ${L.heat && isDust ? ["A05", "A06"].map(code => {
          const a = arrays.find(x => x.id === code);
          return a ? `<ellipse cx="${a.x + a.w / 2}" cy="${a.y + a.h / 2}" rx="92" ry="58" fill="url(#heatGrad)"/>` : "";
        }).join("") : ""}
        ${L.heat && !isDust && (faultString || defect) ? `
          <circle cx="${tx + 72}" cy="${ty + 78}" r="58" fill="url(#heatGrad)"/>
          <circle class="gis-pulse" cx="${tx + 72}" cy="${ty + 78}" r="10" fill="#ff5c7a"/>
        ` : ""}
        ${L.heat && defect ? `
          <g>
            <rect x="${labelX}" y="${labelY - 17}" width="${labelW}" height="24" rx="7" fill="rgba(7,17,31,.86)" stroke="rgba(255,92,122,.45)"/>
            <text x="${labelX + 9}" y="${labelY}" fill="#ffd5dd" font-size="11" font-weight="700"><title>${this.esc(heatLabel)}</title>${this.esc(heatLabel)}</text>
          </g>
        ` : ""}
        ${L.route ? `
          <path d="M690,365 Q${(dx + tx) / 2},${Math.min(dy, ty) - 58} ${tx + 72},${ty + 78}" fill="none" stroke="#35e0ff" stroke-width="2.5" stroke-dasharray="8 7"/>
          <circle cx="${dx}" cy="${dy}" r="6" fill="#35e0ff"/>
        ` : ""}
        ${L.devices ? `
          <g><rect x="650" y="330" width="76" height="46" rx="10" fill="rgba(47,227,154,.16)" stroke="rgba(47,227,154,.55)"/><text x="664" y="358" fill="#c9ffe9" font-size="12" font-weight="700">机巢02</text></g>
          <g><rect x="322" y="392" width="112" height="34" rx="8" fill="rgba(155,140,255,.16)" stroke="rgba(155,140,255,.5)"/><text x="338" y="414" fill="#ded9ff" font-size="12">升压站/机器人</text></g>
          <g><rect x="70" y="410" width="82" height="28" rx="8" fill="rgba(255,209,102,.13)" stroke="rgba(255,209,102,.42)"/><text x="86" y="429" fill="#ffe6a3" font-size="11">运维一班</text></g>
        ` : ""}
      </svg>`;
  },

  toggleLayer(key) {
    this.gisLayers[key] = !this.gisLayers[key];
    this.render();
  },

  geoJsonCoords(geometry, out = []) {
    if (!geometry) return out;
    const walk = (v) => {
      if (typeof v[0] === "number" && typeof v[1] === "number") out.push(v);
      else if (Array.isArray(v)) v.forEach(walk);
    };
    walk(geometry.coordinates);
    return out;
  },

  geoJsonOverlay() {
    const features = this.state.gis?.geoJson?.features;
    if (!Array.isArray(features) || !features.length) return "";
    const coords = features.flatMap(f => this.geoJsonCoords(f.geometry));
    if (!coords.length) return "";
    const xs = coords.map(c => c[0]), ys = coords.map(c => c[1]);
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    const pad = 46, w = 820 - pad * 2, h = 470 - pad * 2;
    const sx = maxX === minX ? 1 : w / (maxX - minX);
    const sy = maxY === minY ? 1 : h / (maxY - minY);
    const scale = Math.min(sx, sy);
    const project = ([x, y]) => [
      pad + ((x - minX) * scale) + (w - (maxX - minX) * scale) / 2,
      470 - pad - ((y - minY) * scale) - (h - (maxY - minY) * scale) / 2,
    ];
    const ringPath = ring => ring.map((c, i) => `${i ? "L" : "M"}${project(c)[0].toFixed(1)},${project(c)[1].toFixed(1)}`).join(" ") + "Z";
    return `<g class="geojson-layer">${features.map(f => {
      const g = f.geometry;
      if (!g) return "";
      if (g.type === "Point") {
        const [x, y] = project(g.coordinates);
        return `<circle cx="${x}" cy="${y}" r="5" fill="#35e0ff" stroke="#fff" stroke-width="1.5"/>`;
      }
      if (g.type === "LineString") {
        return `<path d="${ringPath(g.coordinates).replace(/Z$/, "")}" fill="none" stroke="#35e0ff" stroke-width="3" stroke-dasharray="8 5"/>`;
      }
      if (g.type === "Polygon") {
        return g.coordinates.map(r => `<path d="${ringPath(r)}" fill="rgba(53,224,255,.10)" stroke="#35e0ff" stroke-width="2"/>`).join("");
      }
      if (g.type === "MultiPolygon") {
        return g.coordinates.flat().map(r => `<path d="${ringPath(r)}" fill="rgba(53,224,255,.10)" stroke="#35e0ff" stroke-width="2"/>`).join("");
      }
      return "";
    }).join("")}</g>`;
  },

  async uploadGeoJson(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const geoJson = JSON.parse(text);
      await this.api("/api/gis/geojson", { body: { name: file.name, geoJson } });
      this.toast("GeoJSON 图层已导入");
    } catch (e) {
      this.toast("GeoJSON 导入失败：" + e.message);
    } finally {
      event.target.value = "";
    }
  },

  startNavigation() {
    this.toast(Lab.route(findId(this.state.workOrders,this.selectedWO)?.stringId==="A05/A06").route);
  },

  integrationsView() {
    const connectors = [...this.state.connectors].sort((a,b)=>Number(b.simulateOutage)-Number(a.simulateOutage));
    const pending=this.state.outbox.filter(m=>m.status!=="已送达");
    const mappings = this.state.mappings || [];
    const logs = this.state.integrationLogs || [];
    return `
      <div class="page-head">
        <div><h2>SCADA / PMS / EAM / 设备云集成中心</h2><p>当前使用内置适配器模拟数据交换；真实项目按协议驱动、字段映射、鉴权和 Webhook 替换，不改变前端闭环。</p></div>
        <div class="actions">
          <button class="btn" onclick="App.trigger('fuse')">产生外部告警</button>
          <button class="btn primary" onclick="App.syncAll()">全部连通性检查</button>
        </div>
      </div>
      <div class="quality"><b>集成通道 ${connectors.length} 个</b><span>模拟故障 ${connectors.filter(c=>c.simulateOutage).length} 个</span><button class="flat" onclick="document.querySelector('.outbox-status')?.scrollIntoView({block:'center'})" ${pending.length?"":"disabled"}>待同步 ${pending.length} 条</button></div>
      <div class="grid connector-grid">
        ${connectors.map(c => `
          <div class="card connector-card">
            <div class="flex-between">
              <b>${this.esc(c.name)}</b>
              <span class="badge ${c.simulateOutage||c.lastStatus==="失败"?"red":c.lastStatus === "成功" ? "green" : c.lastStatus === "待接入" || c.lastStatus === "未配置" ? "yellow" : "blue"}">${this.esc(c.lastStatus || c.status)}</span>
            </div>
            <div class="note mt12">${this.esc(c.system)} · ${this.esc(c.direction)}</div>
            <div class="kv mt12">
              <div class="k">端点</div><div class="endpoint">${this.esc(c.endpoint)}</div>
              <div class="k">对象</div><div>${this.esc(c.objects)}</div>
              <div class="k">最近同步</div><div>${this.esc(c.lastSync || "—")}</div>
            </div>
            <div class="pill-row mt12">
              <button class="btn sm" onclick="App.syncConnector('${c.id}')">测试/同步</button>
              <button class="btn sm ghost" onclick="App.toggleOutage('${c.id}', ${c.simulateOutage ? "false" : "true"})">${c.simulateOutage ? "恢复" : "模拟超时"}</button>
            </div>
          </div>`).join("")}
      </div>
      <div class="grid integration-bottom mt12">
        <div class="card">
          <h3>字段与协议映射</h3>
          <div class="table-wrap">
            <table class="table">
              <thead><tr><th>演示数据</th><th>外部系统对象</th><th>协议/接口</th><th>频率</th></tr></thead>
              <tbody>
                ${mappings.map(m => `<tr><td>${this.esc(m.source)}</td><td>${this.esc(m.target)}</td><td>${this.esc(m.protocol)}</td><td>${this.esc(m.frequency)}</td></tr>`).join("")}
              </tbody>
            </table>
          </div>
          <h3 class="mt12">对外 Webhook</h3>
          <div class="api-box">
            <div><b>SCADA/PMS 告警推送</b></div>
            <code>POST /api/webhooks/scada-alarm</code>
            <p class="note">Body 示例：{"eventId":"EXT-001","scenario":"fuse"}；配置 PVOM_WEBHOOK_SECRET 后启用 HMAC 签名，eventId 自动幂等。</p>
            <div class="mt12"><b>EAM 状态回调</b></div>
            <code>POST /api/webhooks/eam-callback</code>
            <p class="note">Body 示例：{"eventId":"EAM-EVT-001","woCode":"WO-...","status":"DISPATCHED"}。</p>
          </div>
        </div>
        <div class="card">
          <h3>集成同步日志</h3>
          <div class="integration-log-list">
            ${logs.length ? logs.slice(0, 30).map(l => `
              <div class="int-log">
                <div class="int-log-head">
                  <span class="badge ${l.direction === "入站" ? "blue" : "green"}">${l.direction}</span>
                  <b>${this.esc(l.connectorName || l.connector)}</b>
                  <span class="int-time">${l.ts}</span>
                </div>
                <div class="list-meta"><b>${this.esc(l.action)}</b> · ${this.esc(l.summary)}</div>
                ${l.externalId ? `<div class="int-ext">外部单号：${this.esc(l.externalId)} · ${l.latencyMs || 0}ms</div>` : ""}
              </div>`).join("") : `<div class="empty">暂无同步记录</div>`}
          </div>
        </div>
      </div>
      <div class="card mt12">
        <h3>可靠消息箱 / Outbox 重试 <span class="tag">模拟外部系统超时、失败重试与幂等键</span></h3>
        <div class="table-wrap">
          <table class="table">
            <thead><tr><th>时间</th><th>通道</th><th>动作</th><th>幂等/外部键</th><th>尝试</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>
              ${(this.state.outbox || []).filter((m,i)=>i<12||m.status!=="已送达").map(m => `<tr>
                <td>${m.ts}</td><td>${this.esc(m.connector)}</td><td>${this.esc(m.action)}</td>
                <td class="outbox-status">${this.esc(m.idempotencyKey || m.externalId || "—")}</td>
                <td>${m.attempts}</td>
                <td>${this.statusBadge(m.status)}</td>
                <td>${m.status === "待重试" ? `<button class="btn sm primary" onclick="App.retryOutbox('${m.id}')">重试</button>` : "—"}</td>
              </tr>`).join("") || `<tr><td colspan="7" class="empty">暂无出站消息，执行工单流转后生成</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>`;
  },

  async toggleOutage(id, enabled) {
    try {
      await this.api(`/api/integrations/${id}/failure`, { body: { enabled } });
      this.toast(enabled ? "已模拟该通道故障，后续消息进入重试队列" : "通道已恢复");
    } catch (e) { this.toast(e.message); }
  },

  async retryOutbox(id) {
    try {
      await this.api(`/api/integrations/outbox/${id}/retry`);
      this.toast("消息重试成功");
    } catch (e) { this.toast(e.message); }
  },

  async syncConnector(id) {
    try {
      await this.api(`/api/integrations/${id}/sync`);
      this.toast("同步检查完成");
    } catch (e) { this.toast(e.message); }
  },

  async syncAll() {
    try {
      await this.api("/api/integrations/sync-all");
      this.toast("全部通道检查完成");
    } catch (e) { this.toast(e.message); }
  },

  reportView() {
    const k = this.state.kpi;
    const closed = this.state.workOrders.filter(w => w.status === "已关闭");
    return `
      <div class="page-head">
        <div><h2>运维分析报告</h2><p>巡检效率、缺陷闭环、电量恢复与少人化指标</p></div>
        <div class="actions">
          <button class="btn" onclick="App.exportWorkOrdersCsv()">导出工单CSV</button>
          <button class="btn primary" onclick="window.print()">打印 / 导出PDF</button>
        </div>
      </div>
      <div class="report-hero">
        <div class="card">
          <h3>本次模拟结果 · 周期为规划目标</h3>
          <div class="report-kpis">
            <div class="mini">巡检周期<b>${k.manualCycleDays}→${k.targetCycleDays}天</b></div>
            <div class="mini">缺陷定位<b>${k.avgLocateMin==null?"暂无":k.avgLocateMin+"分钟"}</b></div>
            <div class="mini">工单闭环率<b>${k.closedOrderRate==null?"暂无":k.closedOrderRate+"%"}</b></div>
            <div class="mini">预计日恢复电量<b>${this.fmt(k.recoveredKwh)} kWh</b></div>
          </div>
          <div class="table-wrap mt12">
            <table class="table">
              <thead><tr><th>工单</th><th>缺陷</th><th>位置</th><th>状态</th><th>恢复电量</th><th>关闭时间</th></tr></thead>
              <tbody>
                ${this.state.workOrders.map(w => `<tr>
                  <td>${w.code}</td><td>${this.esc(w.title)}</td><td>${this.esc(w.location)}</td>
                  <td>${this.statusBadge(w.status)}</td><td>${w.status==="已关闭"?(w.creditedKwh??w.lossKwhPerDay)+" kWh/日":"待验收"}</td><td>${w.closedAt || "—"}</td>
                </tr>`).join("") || `<tr><td colspan="6" class="empty">暂无工单</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
        <div class="card">
          <h3>工单验收进度</h3>
          <p>已关闭 ${closed.length} 单，待验收或处理中 ${this.state.workOrders.length-closed.length} 单</p>
          <progress aria-label="闭环进度" value="${closed.length}" max="${this.state.workOrders.length||1}"></progress>
          <h3>报告结论</h3>
          <p class="note">系统以无人机自动巡检扩大复杂地形覆盖，以组串电气数据减少无效飞行，以工单状态机连接现场处置和复飞验证，形成可审计闭环。</p>
          <div class="timeline mt12">
            ${this.state.events.slice(-10).reverse().map(e => `<div class="tl-item"><div class="tl-time">${e.ts}</div>${this.esc(e.text)}</div>`).join("")}
          </div>
        </div>
      </div>`;
  },

  consoleView() {
    const sectionViews=["overview","monitor","missions","ai","ai","orders","missions","report"];
    const steps = [
      "重置为干净演示数据", `注入 ${this.state.assetBook?.target||""} 组串断路故障`, "自动创建无人机复核任务",
      "等待 AI 生成缺陷与组件定位", "确认缺陷并生成工单", "完成派发、接单、到达、处理",
      "自动复飞验证并恢复电流", "关闭工单并输出报告",
    ];
    return `
      <div class="page-head">
        <div><h2>展位 / 竞赛演示控制台</h2><p>支持一键自动巡演、手动分支场景和数据重置</p></div>
      </div>
      <div class="grid console-grid">
        <div class="card">
          <h3>自动巡演</h3>
          <p class="note">约 1—2 分钟完成主闭环，任务进度已做演示加速。重复点击注入或确认不会生成重复工单。</p>
          <div class="pill-row">
            <button class="btn success mt12" onclick="if(confirm('自动巡演会重置共享演示数据，系统仅保留最近一次重置前快照。继续？'))App.autoDemo()">${this.auto ? "巡演进行中" : "启动自动闭环演示"}</button>
            <button class="btn ghost mt12" onclick="App.toggleAutoPause()" ${this.auto ? "" : "disabled"}>${this.autoPaused ? "继续" : "暂停"}</button>
            <button class="btn ghost mt12" onclick="App.skipAutoWait()" ${this.auto ? "" : "disabled"}>跳过等待</button>
            <button class="btn danger mt12" onclick="App.stopAuto()" ${this.auto ? "" : "disabled"}>终止</button>
          </div>
          ${this.autoStep ? `<div class="auto-step mt12">当前步骤：${this.esc(this.autoStep)}</div>` : ""}
          <button class="btn danger mt12" onclick="if(confirm('重置共享演示数据？设备台账将保留。如需恢复样例，请进入设备台账。'))App.resetDemo()">重置数据</button>
        </div>
        <div class="card">
          <h3>手动异常注入</h3>
          <div class="flex" style="flex-direction:column;align-items:stretch">
            <button class="btn warn" onclick="App.trigger('fuse')">组串熔断器/连接器故障</button>
            <button class="btn" onclick="App.trigger('dust')">沙尘暴后大面积积灰</button>
            <button class="btn primary" onclick="App.createMission('inspect',Assets.target()?.arrayId)">手动创建巡检任务</button>
          </div>
          <p class="note mt12">所有异常、影像、IV 曲线、人员和工单均为模拟数据；接口按真实设备接入设计。</p>
        </div>
        <div class="card">
          <h3>演示脚本</h3>
          ${steps.map((s, i) => `<button class="script-line" data-view="${sectionViews[i]}" title="打开对应页面"><span class="idx">${i + 1}</span><span>${s}</span></button>`).join("")}
        </div>
      </div>
      <div class="card mt12">
        <h3>预留真实接入接口</h3>
        <div class="pill-row">
          ${["MQTT 遥测网关", "Modbus 逆变器/汇流箱", "IEC 104 升压站", "无人机机巢云API", "机器人平台", "真实AI识别服务", "飞书/短信通知", "企业工单系统"].map(x => `<span class="badge blue">${x}</span>`).join("")}
        </div>
      </div>`;
  },

  exportWorkOrdersCsv() {
    const headers = ["工单号", "标题", "位置", "设备编码", "状态", "责任人", "损失kWh/日", "外部EAM单号", "外部PMS单号", "创建时间", "关闭时间"];
    const rows = this.state.workOrders.map(w => [
      w.code, w.title, w.location, w.deviceCode||"", w.status, w.assignee, w.lossKwhPerDay || 0,
      w.externalIds?.eam || "", w.externalIds?.pms || "", w.ts, w.closedAt || "",
    ]);
    const csv = [headers, ...rows].map(r => r.map(v => `"${String(v ?? "").replace(/"/g, '""')}"`).join(",")).join("\r\n");
    const blob = new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `光伏巡检工单_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    this.toast("工单 CSV 已导出");
  },

  selectWO(id) { this.selectedWO = id; this.selectedDefect=findId(this.state.workOrders,id)?.defectId; this.render(); },
  selectDefect(id) { this.selectedDefect = id; this.selectedWO=findId(this.state.defects,id)?.workOrderId; this.render(); },

  async trigger(kind) {
    try {
      await this.api("/api/sim/trigger", { body: { scenario: kind } });
      this.toast(kind === "fuse" ? "已注入组串断路异常" : "已注入积灰异常");
    } catch (e) { this.toast(e.message); }
  },

  async resetDemo() {
    this.stopAuto();
    this.runId++;
    this.orderFilter="";this.zone=Assets.target()?.arrayId;this.selectedWO = null;
    this.selectedDefect = null;
    await this.api("/api/sim/reset");
    this.toast("演示数据已重置，设备台账已保留");
    this.setView("overview");
  },

  async createMission(type, target, workOrderId = null) {
    try {
      const m = await this.api("/api/missions", { body: { type, target, workOrderId } });
      this.toast("巡检任务已创建：" + m.id);
      this.setView("missions");
      return m;
    } catch (e) { this.toast(e.message); }
  },

  async confirmDefect(id) {
    try {
      const wo = await this.api(`/api/defects/${id}/confirm`);
      this.selectedWO = wo.id;
      this.orderFilter="";this.toast("已生成工单 " + wo.code);
      this.setView("orders");
    } catch (e) { this.toast(e.message); }
  },

  async transition(id, action, extra = {}) {
    try {
      const note = action === "complete"
        ? (extra.verifyOutcome === "fail" ? "现场处理后模拟复飞指标仍未恢复。" : "现场处理完成，提交复飞验证。")
        : "";
      const path=`/api/work-orders/${id}/transition`;
      const body={action,note,...extra,requestId:Date.now()+"-"+Math.random(),expectedStatus:findId(this.state.workOrders,id)?.status};
      if(this.offline||Pilot.queue().length){
        if(Pilot.queue().some(x=>x.path===path))return this.toast("请先同步此工单的上一步");
        Pilot.stash(path,body);this.render();return;
      }
      let wo;
      try{wo=await this.api(path,{body})}
      catch(e){if(e instanceof TypeError){Pilot.stash(path,body);return}throw e}
      this.selectedWO = wo.id;
      this.orderFilter="";
      this.render();
      this.toast("工单状态已更新：" + wo.status);
      if (action === "complete") this.setView("missions");
      if (action === "close") this.setView("report");
    } catch (e) { this.toast(e.message); }
  },

  toggleAutoPause() {
    if (!this.auto) return;
    this.autoPaused = !this.autoPaused;
    this.toast(this.autoPaused ? "前端巡演已暂停，后台任务继续" : "自动巡演继续");
    this.render();
  },

  skipAutoWait() {
    this.autoSkip = true;
  },

  stopAuto() {
    if (!this.auto) return;
    this.runId++;
    this.auto = false;
    this.autoPaused = false;
    this.autoSkip = false;
    this.autoStep = "";
    this.toast("自动巡演已终止，可手动继续操作");
    this.render();
  },

  async sleep(ms, runId=this.runId) {
    while(ms>0 || this.autoPaused){
      if(runId!==this.runId) throw Error("AUTO_STOPPED");
      const paused=this.autoPaused;
      if(!paused && this.autoSkip){this.autoSkip=false;return;}
      await new Promise(resolve=>setTimeout(resolve,80));
      if(!paused&&!this.autoPaused) ms-=80;
    }
    if(runId!==this.runId) throw Error("AUTO_STOPPED");
  },

  async waitFor(fn, timeout=30000, interval=700,runId=this.runId) {
    for(let elapsed=0;elapsed<timeout;elapsed+=interval){
      await this.sleep(1,runId);
      await this.refresh(true);
      await this.sleep(1,runId);
      if(fn(this.state)) return;
      await this.sleep(interval,runId);
    }
    throw Error("等待演示状态超时");
  },

  async autoDemo() {
    if (this.auto) return;
    const runId = ++this.runId;
    this.auto = true;
    this.autoPaused = false;
    this.autoSkip = false;
    try {
      this.autoStep = "重置演示数据";
      this.render();
      this.toast("自动巡演开始：重置数据");
      await this.api("/api/sim/reset");
      await this.sleep(1,runId);
      this.orderFilter="";this.selectedWO = null; this.selectedDefect = null;
      this.zone=Assets.target()?.arrayId;this.setView("monitor");
      await this.sleep(800,runId);

      this.autoStep = "注入组串电流异常";
      this.toast("注入组串电流异常");
      await this.api("/api/sim/trigger", { body: { scenario: "fuse" } });
      await this.waitFor(s => s.alarms.some(a => a.status === "活动"), 8000,700,runId);
      await this.sleep(1200,runId);

      this.setView("missions");
      this.autoStep = "无人机复核与 AI 诊断";
      this.toast("无人机自动起飞复核");
      const task=await this.api("/api/missions", { body: { type: "inspect", target: Assets.target()?.arrayId } });
      await this.waitFor(s => s.defects.some(d=>d.alarmId===task.alarmId), 45000,700,runId);
      await this.sleep(1200,runId);

      this.setView("ai");
      const defect = this.state.defects.find(d=>d.alarmId===task.alarmId);
      this.selectedDefect = defect.id;
      await this.sleep(1800,runId);
      const wo = await this.api(`/api/defects/${defect.id}/confirm`);
      if(runId!==this.runId)return;
      this.selectedWO = wo.id;
      this.setView("orders");
      await this.sleep(1200,runId);

      this.autoStep = "工单派发与移动处置";
      const actions = ["dispatch", "accept", "arrive", "process", "complete"];
      for (const action of actions) {
        await this.sleep(1100,runId);
        const current = this.state.workOrders.find(x => x.id === wo.id);
        if (!current) break;
        await this.api(`/api/work-orders/${wo.id}/transition`, {
          body: { action, note: action === "complete" ? "更换熔断器并复测正常。" : "" },
        });
        if (runId!==this.runId) return;
        if (action === "complete") this.setView("missions");
      }

      this.autoStep = "复飞验证与关闭";
      this.toast("正在复飞验证...");
      await this.waitFor(s => {
        const w = s.workOrders.find(x => x.id === wo.id);
        return w && w.verifyPassed;
      }, 45000,700,runId);
      await this.sleep(1000,runId);
      this.setView("orders");
      await this.sleep(1200,runId);
      await this.api(`/api/work-orders/${wo.id}/transition`, { body: { action: "close" } });
      if(runId!==this.runId)return;
      this.setView("integrations");
      await this.sleep(2400,runId);
      this.setView("report");
      this.toast("模拟工单已关闭，实际送达状态请查看系统集成");
    } catch (e) {
      if (e.message !== "AUTO_STOPPED") this.toast("自动巡演中断：" + e.message + "，可手动继续操作");
    } finally {
      if (runId === this.runId) {
        this.auto = false;
        this.autoPaused = false;
        this.autoSkip = false;
        this.autoStep = "";
        this.render();
      }
    }
  },
};

function findId(items, id) {
  return (items || []).find(x => x.id === id);
}

window.App = App;
document.addEventListener("DOMContentLoaded", () => App.init());
