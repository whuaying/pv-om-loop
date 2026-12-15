// V4: live business state and offline reference data have separate lifetimes.
const Decision={
  ctx:null,plan:null,devices:["U01","U02"],error:"",busy:false,
  async load(){
    this.error="";this.ctx=null;this.plan=null;
    try{
      const res=await fetch("/api/v1/context",{cache:"no-store"});
      const body=await res.json();
      if(!body.data)throw Error("模块状态不可用");
      this.ctx=body.data;
      const active=App.state.missions.find(m=>m.planId&&m.status!=="completed");
      if(active){
        const saved=await (await fetch("/api/v1/plans/"+encodeURIComponent(active.planId))).json();
        if(saved.data?.siteRevision===this.ctx.siteRevision&&!this.plan)this.plan=saved.data;
      }
    }catch{this.error="场地数据加载失败，请重新加载。原巡检任务仍可使用。"}
    if(App.view==="decision")App.render();
  },
  async run(action){
    if(this.busy||App.offline)return;
    this.busy=true;this.error="";
    try{
      const p=this.plan,c=this.ctx;
      if(action==="preview"){
        this.plan=null;
        this.plan=await App.api("/api/v1/plans/preview",{body:{available:this.devices,siteRevision:c.siteRevision,assetRevision:c.assetRevision}});
      }else if(action==="commit"){
        this.plan=await App.api("/api/v1/plans/commit",{body:{previewId:p.previewId,inputRevision:p.inputRevision,idempotencyKey:p.previewId}});
        App.toast("已加入模拟巡检队列");
      }else{
        this.plan=null;
        await App.api("/api/sim/trigger",{body:{scenario:action}});
      }
    }catch(e){this.error=e.message}
    finally{this.busy=false;if(App.view==="decision")App.render()}
  },
  toggle(el){
    this.devices=el.checked?[...this.devices,el.value]:this.devices.filter(d=>d!==el.value);
    this.plan=null;this.error="";App.render();
  },
  map(site,routes){
    const panels=site.arrays.map(a=>{
      const [x,y]=a.center,[w,h]=a.sizeM;
      const active=routes.some(r=>r.arrayId===a.id);
      return `<rect x="${x-w/2}" y="${330-y-h/2}" width="${w}" height="${h}" rx="7" fill="${active?"#b6e9dd":"#dce9f6"}"/>
      <text x="${x}" y="${330-y+7}">${App.esc(a.id)}</text>`
    }).join("");
    return `<svg viewBox="-48 0 696 375" role="img" aria-label="局部米制场地与模拟往返路线">${panels}
      ${routes.map(r=>`<polyline points="${r.points.map(p=>p.enu[0]+","+(330-p.enu[1])).join(" ")}" fill="none" stroke="${r.droneId==="U01"?"#1472c5":"#a64d13"}" stroke-width="3" stroke-dasharray="8 5"/>`).join("")}
      ${site.fleet.map(d=>`<circle cx="${d.dock[0]}" cy="${330-d.dock[1]}" r="7" fill="#193954"/><text x="${d.dock[0]}" y="${360-d.dock[1]}">${App.esc(d.id)}</text>`).join("")}</svg>`
  },
  view(){
    const c=this.ctx,p=this.plan,site=c?.site,slots=c?.forecast?.windows;
    if(p?.planId&&!App.state.missions.some(m=>m.planId===p.planId))this.plan=null;
    const why={BATTERY:"超出模拟续航",NO_DEVICE:"无空闲设备",WINDOW_END:"窗口不足",WEATHER_REVIEW:"天气待复核"};
    const alerts=App.state.alarms.filter(a=>a.status==="活动"&&["fuse","dust"].includes(a.scenario));
    return `<div class="page-head"><div><h2>智能巡检决策</h2><p>模拟排程 · 故障优先 · 只生成站内任务</p></div>
      <div class="actions"><button class="btn" onclick="Decision.load()">重新加载</button><button class="btn" data-view="missions">巡检任务 →</button></div></div>
      <div class="actions"><button class="btn" onclick="Decision.run('fuse')">模拟低电流</button><button class="btn" onclick="Decision.run('dust')">模拟积灰</button>
      ${(site?.fleet||[]).map(d=>`<label class="btn"><input type="checkbox" value="${App.esc(d.id)}" ${this.devices.includes(d.id)?"checked":""} onchange="Decision.toggle(this)"> ${App.esc(d.id)}</label>`).join("")}
      <button class="btn primary" ${!site||App.offline||this.busy?"disabled":""} onclick="Decision.run('preview')">预演排程</button></div>
      ${this.error?`<p role="alert" class="down">${App.esc(this.error)}</p>`:""}
      <div class="grid two-col mt12"><section class="card"><h3>场地与路线 <span class="tag">${App.esc(c?.siteRevision||"等待加载")}</span></h3>
      <div class="dmap">${site?this.map(site,p?.routes||[]):"暂无场地图"}</div>
      <p class="note">北向上 · 东北天坐标（米） · 蓝线 U01，棕线 U02 · 模拟往返，非导航</p></section>
      <section class="card"><h3>${p?.planId?"已派发 · "+App.esc(p.planId):"巡检优先级"}</h3>
      ${!p?alerts.map(a=>`<p>${App.esc(a.level)} · ${App.esc(a.location)}</p>`).join("")||'<p class="note">当前无待巡告警。可模拟低电流和积灰后预演。</p>':""}
      ${p&&!p.jobs.length?"暂无未分配的活动告警。":""}
      ${p?.jobs.map(j=>{
        const r=p.routes.find(v=>v.jobId===j.id);
        const mission=p.planId&&App.state.missions.find(m=>m.planId===p.planId&&m.jobId===j.id);
        return `<div class="current-proof"><b>P${j.priority}　${App.esc(j.arrayId)}　${App.esc(j.reason)}</b><br>${r?`${App.esc(r.droneId)}　${r.startSec}–${r.endSec} 秒　${r.lengthM} 米`:why[p.pending.find(v=>v.jobId===j.id)?.reason]}${mission?`　·　${mission.status==="completed"?"已完成":App.esc(mission.status)} ${Math.round(mission.progress)}%`:""}</div>`
      }).join("")||""}
      ${p?`<p>已覆盖 ${p.routes.length} / ${p.jobs.length} 项　预计 ${p.makespanSec} 秒</p>`:""}
      ${p?.previewOnly&&p.routes.length&&!p.pending.length?`<button class="btn primary" onclick="Decision.run('commit')">确认模拟派发</button>`:""}
      <p class="note">按最早完成时间选机。模拟速度 8 m/s，每架次续航 20 分钟，预留 20%。演示按约 10 倍速推进。</p>
      <button class="flat" data-view="cleaning">查看清洗决策 →</button></section></div>
      <section class="card mt12"><h3>模块接入状态</h3><div class="actions">${Object.entries(c?.modules||{}).map(([k,v])=>`<span class="tag">${App.esc(k)} · ${v==="mock"?"模拟":App.esc(v)}</span>`).join("")}</div>
      <p>${slots?.map(w=>`预报回放　${App.esc(w.start)} 至 ${App.esc(w.end)} · 风速 ${App.esc(w.wind10mMs??"缺测")} m/s`).join("；")||"预报不可用"}　${p?"计算时刻 "+App.esc(p.asOf):""}</p>
      <p class="note">数据均按样例时钟联调。场地和设备编号待企业确认，降级时可返回原巡检任务。</p></section>`
  }
};

const ValueLab={
  cleaning:[["每区日电量 kWh",10000],["电价 元/kWh",.35],["收益周期 天",5],["恢复比例 %",80],["清洗 元/区",600],["用水 m³/区",5]],
  value:[["人工 人时",24],["协同 人时",8],["时薪 元",50],["人工里程 km",100],["协同里程 km",40],["车辆 元/km",2],["架次",4],["每架次 元",30],["飞行分钟",80],["每分钟 元",1],["年轮数",24],["新增年运维 元",6000],["新增投资 元",60000]],
  view(){
    const clean=App.view==="cleaning";
    return `<div class="page-head"><div><h2>${clean?"积灰清洗决策":"降本增效驾驶舱"}</h2><p>六方阵演示站 · 可编辑假设 · 未经企业验证</p></div><button class="btn" data-view="${clean?"value":"cleaning"}">${clean?"降本增效":"清洗决策"} →</button></div>
    <section class="card"><h3>${clean?"清洗参数":"同覆盖、同检出水平假设下的投入"}</h3>
    <form class="vparams" onsubmit="return false" oninput="ValueLab.update()">${this[App.view].map(([name,v],i)=>`<label>${name}<input type="number" required min="0" max="${name.includes("%")?100:1e8}" step="${["年轮数","架次","收益周期 天"].includes(name)?1:"any"}" name="${i}" value="${v}"></label>`).join("")}</form>
    <p class="note">仅当前会话有效。${clean?"随电流刷新估算，未计降雨和再次积灰。":"人时和里程手工输入。请避免架次和分钟费用重复计费，未计清洗收益。"}</p></section><div id="vresult">${this.result()}</div>`
  },
  update(){
    const form=document.querySelector(".vparams"),div=document.querySelector("#vresult");
    if(!form||!div)return;
    if(!form.checkValidity()){div.innerHTML='<p role="alert">请检查输入范围</p>';return}
    for(const [k,v] of new FormData(form))this[App.view][k][1]=Number(v);
    div.innerHTML=this.result();
  },
  result(){
    const p=this[App.view].map(x=>x[1]),n=v=>v.toLocaleString("zh-CN",{maximumFractionDigits:2});
    const summary=rows=>`<div class="grid summary mt12">${rows.map(([name,v,unit])=>App.kpiCard(name,v==null?"—":n(v),unit,"模拟测算")).join("")}</div>`;
    const table=(titles,rows,note)=>`<section class="card table-wrap mt12"><table class="table"><thead><tr>${titles.map(t=>`<th>${t}</th>`).join("")}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${App.esc(String(v))}</td>`).join("")}</tr>`).join("")}</tbody></table><p class="note">${note}</p></section>`;
    if(App.view==="cleaning"){
      const [energy,price,days,eff,wash,water]=p,s=App.state,ratio=x=>x.current/x.baseCurrent;
      const refs=s.strings.filter(x=>x.status==="normal"&&!["A05","A06"].includes(x.arrayId)).map(ratio).filter(Number.isFinite);
      const ref=refs.length?App.median(refs):0;
      let net=0,count=0,skip=0;
      const rows=s.arrays.map(a=>{
        const group=s.strings.filter(x=>x.arrayId===a.id),fault=group.some(x=>x.status==="fault");
        const valid=!fault&&ref>0&&group.length&&group.every(x=>Number.isFinite(ratio(x)));
        const loss=valid?Math.max(0,1-App.median(group.map(ratio))/ref):0;
        const gain=loss*energy*days*price*eff/100;
        const candidate=valid&&s.scenario.dust&&["A05","A06"].includes(a.id);
        const yes=candidate&&gain>wash;
        if(yes){net+=gain-wash;count++}else if(valid)skip++;
        return [a.id,valid?n(loss*100)+"%":"—",candidate?n(gain):"—",candidate?n(gain-wash):"—",fault?"先排查故障":!valid?"缺少对照":!candidate?"无积灰告警":yes?"建议清洗":"暂缓清洗"]
      });
      return summary([["建议清洗",count,"区"],["周期净收益",net,"元"],["对比全洗少支出",skip*wash,"元"],["预计少用水",skip*water,"m³"]])+table(["方阵","归一电流降幅","恢复收益 / 元","净收益 / 元","建议"],rows,"按各串电流与基准电流比值的中位数，对比非积灰区正常串。仅积灰告警区估算收益，故障及无对照区不计节省。净收益 = 降幅 × 日电量 × 周期 × 恢复比例 × 电价 − 清洗费。")
    }
    const [manual,auto,rate,km,drive,unit,trips,fee,minutes,minute,rounds,fixed,buy]=p;
    const base=manual*rate+km*unit,cost=auto*rate+drive*unit+trips*fee+minutes*minute,annual=(base-cost)*rounds-fixed;
    const rows=[["保守 +20%",1.2],["基准",1],["乐观 −20%",.8]].map(([label,f])=>{
      const saving=(base-cost*f)*rounds-fixed;
      return [label,n(cost*f),n(base-cost*f),n(saving),saving>0&&buy?n(buy/saving)+" 年":"—"]
    });
    return summary([["人工每轮",base,"元"],["协同每轮",cost,"元"],["年现金净节省",annual,"元"],["静态回收期",annual>0&&buy?buy/annual:null,"年"]])+table(["协同成本情景","协同元/轮","单轮节省 / 元","年净节省 / 元","回收期"],rows,"年净节省 = 单轮差额 × 年轮数 − 新增年运维。仅用于等覆盖假设下的预算对比，未验证实际年容量。年净节省非正或无投资时不列回收期。")
  }
};
