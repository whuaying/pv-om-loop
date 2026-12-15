// Registry edits are staged against a server revision. Only the server derives KKS codes.
const Assets={
  fields:["id","inverter","mppt","module"],
  target(){
    return App.state.strings.find(x=>x.id===App.state.assetBook?.target);
  },
  start(){
    this.revision=App.state.assetBook?.revision;
    this.selected=this.target()?.id;
    this.pending=null;
    this.error="";
    this.info="";
  },
  pick(id){
    this.selected=id;
    this.pending=null;
    this.error=this.info="";
    App.render();
  },
  async preview(payload){
    try{
      this.pending=null;
      this.error=this.info="";
      const body={...payload,revision:this.revision};
      const result=await App.api("/api/assets",{body:{...body,preview:true}});
      if(result.changes.length)this.pending={body,changes:result.changes};
      else this.info="当前台账与预览内容一致";
    }catch(e){this.error=e.message}
    if(App.view==="assets")App.render();
  },
  async file(file){
    if(!file)return;
    try{
      if(file.size>2000000)throw Error("文件请控制在 2 MB 内");
      const text=await file.text();
      if(file.name.toLowerCase().endsWith(".json")){
        const data=JSON.parse(text);
        await this.preview({rows:Array.isArray(data)?data:data.rows});
      }else await this.preview({csv:text});
    }catch(e){this.pending=null;this.error=e.message;App.render()}
  },
  async save(){
    if(!this.pending||this.busy)return;
    this.busy=true;
    try{
      const result=await App.api("/api/assets",{body:this.pending.body});
      this.pending=null;
      this.revision=result.book.revision;
      this.info="已保存 "+result.changes.length+" 路映射，未关闭记录已核对";
      this.error="";
    }catch(e){this.error=e.message}
    finally{this.busy=false;if(App.view==="assets")App.render()}
  },
  exportCSV(){
    const csv=[this.fields.join(","),...App.state.strings.map(x=>this.fields.map(k=>x[k]).join(","))].join("\r\n");
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob(["\ufeff"+csv],{type:"text/csv;charset=utf-8"}));
    a.download="光伏组串台账.csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),500);
  },
  view(){
    const {strings,arrays,assetBook:book}=App.state;
    if(!book)return '<div class="card">当前服务或离线快照未提供台账，请连接新版服务。</div>';
    if(!this.selected)this.start();
    const item=strings.find(x=>x.id===this.selected)||this.target();
    const group=strings.filter(x=>x.arrayId===item.arrayId);
    const peers=group.filter(x=>x.inverter===item.inverter&&x.mppt===item.mppt);
    const labels={id:"组串",inverter:"逆变器",mppt:"MPPT 通道",module:"示例组件"};
    return `<div class="page-head"><div><h2>设备台账</h2><p>${book.notice} · ${book.count} 路组串 · 版本 ${book.revision.slice(0,8)}</p></div>
     <div class="actions"><button class="btn" onclick="Assets.start();App.render()">重新加载</button>
     <button class="btn" onclick="Assets.preview({restoreSample:true})">预览恢复全部样例</button>
     <button class="btn" onclick="Assets.exportCSV()">导出 CSV 模板</button>
     <label class="btn primary">导入 CSV / JSON<input type="file" accept=".csv,.json" hidden onchange="Assets.file(this.files[0])"></label></div></div>
     <div class="quality"><b>${book.corrected.length?"已同步 "+book.corrected.length+" 条关联记录":"编号一致性检查通过"}</b><span>断路演示目标　${this.target().deviceCode}</span></div>
     ${this.error?`<p role="alert" class="down">${App.esc(this.error)}</p>`:""}
     ${this.info?`<p role="status" class="up">${App.esc(this.info)}</p>`:""}
     ${this.pending?`<section class="card changes"><h3>${this.pending.body.restoreSample?"恢复样例映射":"确认变更"} · ${this.pending.changes.length} 路</h3>
        <div class="list">${this.pending.changes.map(c=>`<div class="list-item">${App.esc(c.before)}　→　<b>${App.esc(c.after)}</b></div>`).join("")}</div>
        <p>未关闭的关联记录将同步更新。已关闭记录与历史消息保留原编号。演示重置保留台账。</p>
        <div class="actions"><button class="btn" onclick="Assets.pick(Assets.selected)">取消</button><button class="btn primary" onclick="Assets.save()">确认保存</button></div></section>`:""}
     <section class="card mt12"><h3>组串映射 <select aria-label="台账方阵" onchange="Assets.pick(this.value)">${arrays.map(a=>`<option value="${strings.find(x=>x.arrayId===a.id).id}" ${item.arrayId===a.id?"selected":""}>${a.id}</option>`).join("")}</select></h3>
     <form class="mapping" onsubmit="event.preventDefault();Assets.preview({rows:[Object.fromEntries(new FormData(this))]})">
     ${this.fields.map(k=>`<label>${labels[k]}<input name="${k}" value="${item[k]}" required ${k==="id"?"readonly":""}></label>`).join("")}
     <button class="btn primary">预览修改</button></form>
     <button class="btn sm mt12" onclick="Assets.preview({restoreSample:true,sampleId:Assets.selected})">仅恢复本串样例</button>
     <p class="note">演示重置保留台账。恢复样例会覆盖所选范围的自定义映射，确认前可先导出 CSV 备份。</p>
     <p class="note">同一逆变器与 MPPT 共 ${peers.length} 路　${peers.map(x=>x.code).join(" · ")} ${peers.length<2?" · 无同组对照，需人工复核":""}</p>
     <details><summary>导入说明</summary><p>导出模板后编辑，可只保留要修改的行。UTF-8 CSV 首行或 JSON 数组的字段为 id、inverter、mppt、module。组串 ID 必须已存在，逆变器、通道和组件沿用模板的编号格式。整个批次校验通过后才可确认。</p></details></section>
     <div class="card mt12 table-wrap"><table class="table"><thead><tr><th>组串</th><th>逆变器</th><th>MPPT</th><th>组件</th><th>设备编码</th><th>操作</th></tr></thead><tbody>
     ${group.map(x=>`<tr class="${x===item?"chosen":""}"><td>${x.id}</td><td>${x.inverter}</td><td>${x.mppt}</td><td>${x.module}</td><td>${x.deviceCode}</td><td><button class="btn sm" onclick="Assets.pick('${x.id}');document.querySelector('main').scrollTop=0">编辑</button></td></tr>`).join("")}
     </tbody></table></div>`;
  }
};
