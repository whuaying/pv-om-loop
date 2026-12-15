// One mobile crew, at most one trip per planning horizon. All energy is incremental.
const Cleaning={
  fields:[
    ["energy","每区清洁日电量 kWh",10000],["price","有效电价 元/kWh",.35],
    ["days","预测天数",5,30,1],["eff","默认恢复比例 %",80,100],
    ["labor","人工 元/区",280],["equipment","设备 元/区",200],["transport","运输 元/次",120],
    ["water","用水 m³/区",5],["waterPrice","水价 元/m³",6],["power","能耗费用 元/区",70],
    ["dust","再积灰 %/天",.5,100],["threshold","有效雨量 mm/天",5,500],
    ["rinse","有效降雨去灰 %",65,100],["rainDay","模拟降雨日（0 关闭）",0,30,1],
    ["rain","模拟雨量 mm",12,500],["minSun","最低辐照 W/m²",200,1500],["heat","高温复核线 ℃",58,120]
  ],
  params:null,ctx:null,loading:false,useHistory:true,
  async load(){
    const id=this.request=(this.request||0)+1;
    this.loading=true;this.ctx=null;
    try{
      const res=await fetch("/api/v1/context",{cache:"no-store"});
      const data=(await res.json()).data;
      if(this.request===id)this.ctx=data;
    }catch{}finally{
      if(id===this.request){this.loading=false;if(App.view==="cleaning")this.update()}
    }
  },
  rainDays(p,ctx){
    const start=Date.parse(ctx?.asOf),day=86400000,f=ctx?.forecast;
    const windows=(f?.windows||[]).slice().sort((a,b)=>Date.parse(a.start)-Date.parse(b.start));
    return Array.from({length:p.days},(_,i)=>{
      if(p.rainDay===i+1)return {mm:p.rain,source:"手动情景"};
      const from=start+i*day,to=from+day;
      let mm=0,covered=0,last=from;
      if(Date.parse(f?.fetchedAt)<=start)for(const w of windows){
        const a=w.rainMm===0?Math.max(from,Date.parse(w.start)):Date.parse(w.start);
        const b=w.rainMm===0?Math.min(to,Date.parse(w.end)):Date.parse(w.end);
        // Accumulations crossing a boundary cannot safely be prorated.
        if(a<from||b>to||a<last||!(b>a)||!Number.isFinite(w.rainMm)||w.rainMm<0)continue;
        last=b;covered+=b-a;mm+=w.rainMm;
      }
      return {mm:covered?mm:null,source:covered===day?"完整预报":covered?"部分覆盖":"未知"}
    })
  },
  calculate(s,p,ctx,history=true){
    const median=xs=>{
      const a=xs.slice().sort((a,b)=>a-b),i=Math.floor(a.length/2);
      return a.length%2?a[i]:(a[i-1]+a[i])/2;
    };
    const sun=s.station.weather.irradiance;
    const ratio=x=>x.power*1000/(620*x.baseCurrent);
    const good=x=>Number.isFinite(x.power)&&x.power>=0&&Number.isFinite(x.baseCurrent)&&x.baseCurrent>0&&Number.isFinite(x.temperature);
    const areas=s.dustAreas||[];
    const refs=s.strings.filter(x=>!areas.includes(x.arrayId)&&x.status==="normal"&&good(x)&&x.temperature<p.heat).map(ratio);
    const ref=refs.length>=2?median(refs):0;
    const records=s.workOrders.filter(o=>o.kind==="dust"&&o.status==="已关闭"&&o.verifyPassed&&o.recoveryMetrics?.washSample)
      .sort((a,b)=>b.closedAt.localeCompare(a.closedAt));
    const weather=this.rainDays(p,ctx);
    const cost=p.labor+p.equipment+p.water*p.waterPrice+p.power;
    const rows=s.arrays.map(a=>{
      const g=s.strings.filter(x=>x.arrayId===a.id);
      const block=a.status==="fault"||g.some(x=>x.status==="fault")?"先排查故障":
        !Number.isFinite(sun)||sun<=0||sun<p.minSun?"辐照不足":
        !g.length||g.length!==a.stringCount||!g.every(good)?"采样不全":
        g.some(x=>x.temperature>=p.heat)?"先复核高温":!(ref>0)?"缺少对照":"";
      if(block)return {id:a.id,block};
      const loss=Math.max(0,1-median(g.map(ratio))/ref);
      const candidate=areas.includes(a.id)&&s.scenario.dust;
      const record=records.find(o=>Number.isFinite(o.recoveryMetrics.washSample[a.id]?.efficiency));
      const eff=history&&record?record.recoveryMetrics.washSample[a.id].efficiency:p.eff/100;
      return {id:a.id,loss,candidate,eff,record:history?record?.code:null}
    });
    const eligible=rows.filter(r=>!r.block);
    function simulate(row,when){
      let base=row.loss,washed=base;
      return weather.map(({mm},i)=>{
        if(i===when)washed*=1-row.eff;
        const rain=mm>0&&mm>=p.threshold?1-p.rinse/100:1;
        base*=rain;washed*=rain;
        const kwh=p.energy*(base-washed);
        base+=(1-base)*p.dust/100;
        washed+=(1-washed)*p.dust/100;
        return kwh;
      })
    }
    const sum=xs=>xs.reduce((a,b)=>a+b,0);
    function plan(day,all=false){
      const options=eligible.map(r=>{
        const daily=r.candidate?simulate(r,day):weather.map(()=>0);
        const gain=sum(daily)*p.price;
        return {...r,daily,gain,margin:gain-cost}
      }).sort((a,b)=>b.margin-a.margin);
      const selected=all?options:options.filter(r=>r.candidate&&r.margin>0);
      const daily=weather.map((_,i)=>sum(selected.map(r=>r.daily[i])));
      const spend=selected.length?selected.length*cost+p.transport:0;
      return {day,options,selected,daily,kwh:sum(daily),spend,net:sum(daily)*p.price-spend,water:selected.length*p.water}
    }
    const plans=weather.map((_,day)=>plan(day)),full=plan(0,true);
    const none={day:null,selected:[],daily:weather.map(()=>0),kwh:0,spend:0,water:0,net:0};
    const best=plans.reduce((a,b)=>b.net>a.net+.005?b:a,none);
    return {rows,eligible,weather,cost,full,none,best,plans,records}
  },

  view(){
    if(!this.params)this.params=Object.fromEntries(this.fields.map(([k,,v])=>[k,v]));
    const fields=(from,to)=>this.fields.slice(from,to).map(([k,label,,max,step],i)=>
      `<label>${label}<input name="${from+i}" required type="number" min="${k==="days"?1:0}" max="${max??1000000}" step="${step||"any"}" value="${this.params[k]}"></label>`).join("");
    return `<div class="page-head"><div><h2>积灰清洗决策</h2><p>模拟测算 · 每轮最多出勤一次 · 按周期净收益排序</p></div>
      <div class="actions"><button class="btn" onclick="Cleaning.load()">刷新预报</button>
      <button class="btn" data-view="value">降本增效</button>
      <button class="btn primary" onclick="App.trigger('dust')">模拟积灰</button></div></div>
      <form id="washParams" oninput="Cleaning.update()" onsubmit="return false">
      <section class="card"><div class="vparams">${fields(0,4)}</div>
      <details><summary>清洗成本、用水与降雨情景</summary>
      <div class="vparams">${fields(4,10)}</div><div class="vparams">${fields(10,17)}</div>
      <label><input type="checkbox" name="history" ${this.useHistory?"checked":""}> 优先采用本区最近一次已关闭且复飞通过的清洗效果</label>
      <p class="note">第 1 天从样例时钟起算。手动降雨日仅替换指定日，输入 0 恢复预报。所有费用、阈值和恢复率均为可编辑假设。</p></details></section></form>
      <div id="washOutput">${this.result()}</div>`
  },
  update(){
    const form=document.querySelector("#washParams"),out=document.querySelector("#washOutput");
    if(!form||!out)return;
    const data=new FormData(form);
    if(!form.checkValidity()||Number(data.get("13"))>Number(data.get("2"))){
      out.innerHTML='<p role="alert" class="down">请核对输入范围，模拟降雨日不能超过预测天数。</p>';return
    }
    this.fields.forEach(([k],i)=>this.params[k]=Number(data.get(String(i))));
    this.useHistory=data.has("history");
    const offsets=Array.from(out.querySelectorAll(".table-wrap"),el=>el.scrollLeft);
    const expanded=out.querySelector("details")?.open;
    out.innerHTML=this.result();
    out.querySelectorAll(".table-wrap").forEach((el,i)=>el.scrollLeft=offsets[i]||0);
    if(expanded&&out.querySelector("details"))out.querySelector("details").open=true;
  },
  result(){
    const p=this.params,s=App.state;
    const {rows,eligible,weather,cost,full,none,best,plans,records}=this.calculate(s,p,this.ctx,this.useHistory);
    const n=v=>v==null?"—":v.toLocaleString("zh-CN",{maximumFractionDigits:2});
    const table=(headers,lines)=>`<div class="table-wrap"><table class="table"><thead><tr>${headers.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${lines.map(line=>`<tr>${line.map(v=>`<td>${App.esc(String(v))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    const names=t=>t.selected.map(a=>a.id).join("、")||"—";
    const title=!eligible.length?"等待有效采样":!s.scenario.dust?"当前无积灰告警":best.day===null?"本周期暂缓清洗":best.day===0?"本轮立即清洗":"建议第 "+(best.day+1)+" 天清洗";
    const options=plans[best.day??0].options;
    const lines=[...options,...rows.filter(r=>r.block)].map(r=>{
      const selected=best.selected.some(a=>a.id===r.id);
      return [r.id,r.block?"—":n(r.loss*100)+"%",r.candidate?n(r.eff*100)+"% · "+(r.record||"假设"):"—",
        r.candidate?n(r.gain):"—",r.candidate?n(r.margin):"—",r.block||(!r.candidate?"无积灰告警":selected?"建议清洗":"暂缓清洗")]
    });
    const later=plans.slice(1).sort((a,b)=>b.net-a.net)[0];
    const comparison=[["不洗",none],["全部可评估区立即洗",full],["按区立即洗",plans[0]]];
    if(later)comparison.push(["延后至第 "+(later.day+1)+" 天",later]);
    const partial=weather.some(w=>["未知","部分覆盖"].includes(w.source));
    return `<section class="card mt12"><h3>${title}　${App.esc(names(best))}</h3>
      <div class="grid summary">${[["建议清洗",best.selected.length,"区"],["周期净收益",best.net,"元"],["预计恢复电量",best.kwh,"kWh"],["相比全洗少用水",full.water-best.water,"m³"]].map(([k,v,u])=>App.kpiCard(k,eligible.length?n(v):"—",u,"模拟估算")).join("")}</div>
      <p class="current-proof">${this.loading?"正在加载预报":this.ctx?.forecast?"天气回放 · "+App.esc(this.ctx.forecast.source)+" · "+App.esc(this.ctx.asOf):"预报不可用"}　${p.rainDay?"第 "+p.rainDay+" 天手动模拟 "+p.rain+" mm。":""}${partial?"预报未覆盖完整周期，未知时段未计自然去灰，可能高估清洗收益。":"已按有效雨量修正。"}</p>
      <p class="note">${eligible.length} / ${rows.length} 区可评估 · 相比全部可评估区立即清洗少支出 ${n(full.spend-best.spend)} 元 · 模拟辐照 ${n(s.station.weather.irradiance)} W/m² · 合格历史工单 ${records.length} 单</p></section>
      <section class="card mt12"><h3>方阵收益排序 <span class="tag">${best.day==null?"立即清洗试算":"第 "+(best.day+1)+" 天"}</span></h3>
      ${table(["方阵","功率降幅","恢复率与依据","收益 / 元","扣区内成本 / 元","建议"],lines)}
      <p class="note">同一时刻按基准电流归一化功率，与正常参考串中位数比较。仅积灰告警区估算可恢复电量。故障、高温与缺测区排除。每区 ${n(cost)} 元，运输 ${n(p.transport)} 元每次另扣。</p></section>
      <section class="card mt12"><h3>方案比较</h3>
      ${eligible.length?table(["策略","范围","恢复 kWh","用水 m³","总成本 / 元","净收益 / 元"],comparison.map(([name,t])=>[name,names(t),n(t.kwh),n(t.water),n(t.spend),n(t.net)])):"无可评估区域"}
      <details><summary>逐日收益与降雨依据</summary>${table(["周期日","雨量 mm","依据","建议方案恢复 kWh","恢复收益 / 元"],weather.map((w,i)=>[i+1,n(w.mm),w.source,n(best.daily[i]),n(best.daily[i]*p.price)]))}
      <p class="note">每天比较不洗及清洗后的功率损失。先清洗，再按有效降雨比例减少双方积灰，日末按剩余清洁比例再次积灰。非零降雨仅累计完整落在当日内的预报窗口。未覆盖时段不推定晴天。参数仅本次会话保留，建议不自动派单。</p></details></section>`
  }
};
if(typeof module!=="undefined")module.exports=Cleaning;
