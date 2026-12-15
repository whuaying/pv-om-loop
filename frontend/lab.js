// Deterministic capacity study. Planning assumptions are separate from station telemetry.
const Lab = {
  fields:{
    mw:["装机 MW",null,1,5000],n:["方阵数",60,1,5000],people:["班组人数",4,1,80],rate:["人工 元/时",65,1,500],
    docks:["机巢数量",2,1,20],battery:["续航 分钟",42,10,120],window:["日可飞小时",6,0,12],risk:["异常占比 %",15,0,100],
    buy:["单机巢含机 元",90000,0,2000000],life:["折旧年限",5,1,30],maint:["单巢年维护 元",6000,0,500000],rounds:["年计划轮数",36,1,365],
    minute:["飞行 元/分钟",1,0,100],trip:["每公里 元",4,0,100],flight:["每架次 元",25,0,500],soft:["软基区域 %",25,0,100],offline:["停用机巢数",0,0,20]
  },
  values:{}, road:0,
  params(){return Object.fromEntries(Object.entries(this.fields).map(([k,f])=>[k,this.values[k]??(k==="mw"?App.state.kpi.capacityMw:f[1])]))},
  route(dust=false){
    const meters=(dust?1860:1260)+[0,920,0][this.road];
    return this.road===2?{distanceM:"—",etaMin:"—",route:"道路中断 · 等待人工确认"}:
      {distanceM:meters,etaMin:Math.ceil(meters/70),route:"运维营地 → "+(this.road?"北侧硬化绕行道":"砂石主路")+" → "+(dust?"A05/A06 清洁通道":"A03 检修通道")};
  },
  calculate(p=this.params()){
    const unit=p.mw/p.n, count=Math.max(0,p.docks-p.offline);
    const areas=Array.from({length:p.n},(_,i)=>({id:i+1,soft:i<Math.round(p.n*p.soft/100),
      risk:(i*37%101)+((i%6===2&&App.state.scenario.fuse)||(i%6>=4&&App.state.scenario.dust)?120:0)}))
      .sort((a,b)=>b.risk-a.risk);
    return ["全人工","无人机普查","普查 + 定点复核"].map((name,mode)=>{
      const loads=Array(count).fill(0), tasks=[], missed=[];
      let hours=0,km=0,sorties=0,done=0;
      for(const [index,a] of areas.entries()){
        const abnormal=index<Math.ceil(p.n*p.risk/100), visit=!mode||abnormal;
        const travel=(a.soft?3.8:2.4)+(this.road===1?1.84:0);
        if(visit&&this.road===2){missed.push([a.id,"道路中断"]);continue}
        let dock="地面班组", minutes=0;
        if(mode){
          minutes=Math.ceil(6+unit*(mode===1||abnormal?6:3)+(a.soft?3:0));
          if(!count||minutes>p.battery*.8||minutes>p.window*60){
            missed.push([a.id,!count?"机巢停用":minutes>p.battery*.8?"续航不足":"窗口不足"]);continue;
          }
          const j=loads.indexOf(Math.min(...loads)), slot=p.window*60;
          if(loads[j]%slot+minutes>slot)loads[j]=Math.ceil(loads[j]/slot)*slot;
          dock="机巢 "+(j+1)+" · 第"+(Math.floor(loads[j]/slot)+1)+"天";
          loads[j]+=minutes+12; sorties++;
        }
        if(visit){km+=travel;hours+=travel/15+(a.soft ? .6 : 0)+(mode ? .75 : unit*2)}
        done++;tasks.push({id:a.id,abnormal,minutes,dock,terrain:a.soft?"硬化路口转步行":"常规通道"});
      }
      const capital=mode?p.docks*p.buy:0, fixed=mode?(capital/p.life+p.maint*p.docks)/p.rounds:0;
      hours+=sorties*.12;
      const flightMinutes=tasks.reduce((sum,t)=>sum+t.minutes,0);
      const variable=hours*p.rate+km*p.trip+sorties*p.flight+flightMinutes*p.minute;
      const days=Math.max(Math.ceil(hours/(8*p.people)),Math.ceil(Math.max(0,...loads.map(t=>t-12))/Math.max(1,p.window*60)));
      return {name,capital,flightMinutes,variable,cost:variable+fixed,days,hours,sorties,done,tasks,missed,unit};
    })
  },
  results(){
    const p=this.params(), rows=this.calculate(p), [base,,plan]=rows;
    const yearly=(base.variable-plan.variable)*p.rounds-p.maint*p.docks;
    const comparable=!base.missed.length&&!plan.missed.length;
    const amount=v=>Math.round(v).toLocaleString("zh-CN");
    const peak=Math.max(1,...rows.map(x=>x.cost));
    const best=rows.filter(x=>!x.missed.length).sort((a,b)=>a.cost-b.cost)[0];
    return `<div class="grid study-kpis">
       ${App.kpiCard("最低完整轮成本",best?amount(best.cost):"—"," 元",best?.name||"覆盖未达标")}
       ${App.kpiCard("混合方案节省",comparable?((1-plan.cost/base.cost)*100).toFixed(1):"—"," %","对比全人工 · 含折旧")}
       ${App.kpiCard("静态回收期",comparable&&yearly>0&&Math.max(plan.days,base.days)*p.rounds<=365?(plan.capital/yearly).toFixed(2):"—"," 年",Math.max(plan.days,base.days)*p.rounds>365?"轮数超出年容量":yearly>0?"按计划轮数估算":"年现金节省未转正")}
       ${App.kpiCard("混合方案周期",plan.missed.length?"未完成":plan.days," 天",plan.days*p.rounds>365?"年计划超出可用天数":"按有效窗口排程")}
      </div><section class="card mt12"><h3>方案对照 · 同一批 ${p.n} 个方阵</h3>
      <div class="costs">${rows.map(x=>`<div class="cost"><span>${x.name}</span><div><i style="width:${x.cost/peak*100}%"></i></div><b>${amount(x.cost)} 元${x.missed.length?" · 未完成":""}</b></div>`).join("")}</div>
      <div class="table-wrap"><table class="table"><thead><tr>${["方式","首投 元","每轮 元","元/MW","工时","架次","飞行分钟","完成率","周期"].map(x=>`<th>${x}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(x=>`<tr><td>${x.name}</td><td>${amount(x.capital)}</td><td>${amount(x.cost)}</td><td>${x.done?amount(x.cost/x.done/x.unit):"—"}</td><td>${x.hours.toFixed(1)}</td><td>${x.sorties}</td><td>${x.flightMinutes}</td><td>${(100*x.done/p.n).toFixed(1)}%</td><td>${x.missed.length?"未完成":x.days+" 天"}</td></tr>`).join("")}</tbody></table></div>
      <div class="note mt12">每轮费用包含人工、里程、架次、飞行分钟、折旧和维护。回收期按未扣折旧的年度净节省估算。假设各方案满足相同质量要求，未验证识别率。计划轮数超过年容量时需下调。</div></section>
      <div class="card mt12"><h3>混合调度 · 优先复核 ${plan.tasks.filter(t=>t.abnormal).length} 区 · 未覆盖 ${plan.missed.length} 区</h3>
      <p class="note">${this.route().route}　/　${this.route().distanceM} m　·　${this.route().etaMin} 分钟</p>
      <div class="study-bars">${plan.tasks.slice(0,100).map(t=>`<span class="${t.abnormal?"urgent":""}" title="方阵 ${t.id} · ${t.dock}">${t.id}</span>`).join("")}</div>
      <p class="note">按模拟风险由高到低排列，橙色为重点复核，最多显示前 100 区。${plan.missed.slice(0,12).map(([i,c])=>"A"+i+" "+c).join(" / ")}</p>
      ${plan.tasks.slice(0,6).map(t=>`<div class="study-line"><b>方阵 ${t.id}</b><span>${t.dock}</span><span>${t.terrain}</span><strong>${t.minutes} 分钟</strong></div>`).join("")}
      <button class="btn mt12" onclick="Lab.save()">导出全部排程与假设</button></div>`;
  },
  save(){
    const blob=new Blob([JSON.stringify({parameters:this.params(),road:this.road,plans:this.calculate()},null,2)],{type:"application/json"});
    const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="巡检调度模拟.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),500);
  },
  update(el){
    if(!el.name)return;
    if(el.name==="road")this.road=+el.value;
    else{const [label,def,min,max]=this.fields[el.name];el.value=Math.max(min,Math.min(max,Math.round(+el.value)));this.values[el.name]=+el.value;}
    document.querySelector("#comparison").innerHTML=this.results();
  },
  view(){
    return `<div class="page-head"><div><h2>巡检调度与经济性</h2><p>独立规划沙盘 · 参数均为可修改假设 · 道路选择同步至本机 GIS 和移动导航</p></div><button class="btn" onclick="Lab.values={};Lab.road=0;App.render()">恢复假设</button></div>
      <div class="study"><section class="card"><h3>场站与资源</h3><div class="inputs" onchange="Lab.update(event.target)">
      ${[["场站与人员",["mw","n","people","rate"]],["飞行与地形",["docks","offline","battery","window","risk","soft"]],["成本与折旧",["buy","life","maint","rounds","minute","trip","flight"]]].map(([group,keys],i)=>`
        <details ${i===2?"":"open"}><summary>${group}</summary><div class="inputs">${keys.map(k=>{
          const [name,,min,max]=this.fields[k];
          return `<label>${name}<input name="${k}" type="number" min="${min}" max="${max}" value="${this.params()[k]}"></label>`;
        }).join("")}</div></details>`).join("")}
      <label style="grid-column:1/-1">道路通行<select name="road">${["主路通行","主路阻断 · 北侧绕行","全部阻断"].map((x,i)=>`<option value="${i}" ${i===this.road?"selected":""}>${x}</option>`).join("")}</select></label></div>
      <p class="note">软基区车辆停在硬化路口。飞行保留 20% 续航，周转 12 分钟，按最早空闲机巢分配。模拟任务不会下发给设备。</p></section><div id="comparison">${this.results()}</div></div>`;
  }
};
