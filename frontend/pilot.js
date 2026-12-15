const Pilot={
  key:"pvom-pending-v3",
  queue(){return JSON.parse(localStorage.getItem(this.key)||"[]")},
  stash(path,body){
    const items=this.queue();
    items.push({path,body});
    localStorage.setItem(this.key,JSON.stringify(items));
    App.toast("已保存至本机，联网后按顺序同步");
  },
  async flush(){
    if(this.busy||!this.queue().length)return;
    this.busy=true;
    try{
      while(this.queue().length){
        const {path,body}=this.queue()[0];
        await App.api(path,{body});
        localStorage.setItem(this.key,JSON.stringify(this.queue().slice(1)));
      }
      App.toast("离线记录已同步");
    }catch(e){App.toast("待同步记录已保留 · "+e.message)}
    finally{this.busy=false}
  },
  async photo(file,id){
    if(!file)return;
    try{
      const image=await createImageBitmap(file);
      const scale=Math.min(1,1280/Math.max(image.width,image.height));
      const canvas=document.createElement("canvas");
      canvas.width=image.width*scale;canvas.height=image.height*scale;
      canvas.getContext("2d").drawImage(image,0,0,canvas.width,canvas.height);
      image.close();
      this.stash("/api/photo",{id,photo:canvas.toDataURL("image/jpeg",.78)});
      await this.flush();
    }catch(e){App.toast(e.message)}
  },
  async show(id){
    const {data}=await (await fetch("/api/photo/"+id)).json();
    if(!data)return App.toast("照片暂不可用");
    const d=document.createElement("dialog"),img=new Image();
    img.src=data;img.style.maxWidth="80vw";img.style.maxHeight="80vh";
    d.append(img);document.body.append(d);d.onclick=()=>d.close();d.onclose=()=>d.remove();d.showModal();
  },
  sample(){
    return {asset:"演示 / A03-S11",samples:[8,8,8,.3,.4,.3,null,5,5,5].map((current,i)=>({
      ts:new Date(Date.UTC(2026,11,15,3,0,i*3)).toISOString(),current,peers:i<7?[8.1,8.2,8]:[5.2,5.3,5.1],cleanCurrent:8.1}))}
  },
  async run(source){
    try{
      const data=source==="feed"?(await (await fetch("/api/feed")).json()).data:
        await App.api("/api/replay",{body:source==="sample"?this.sample():JSON.parse(await source.text())});
      if(!data)throw Error("暂未收到外部遥测");
      this.data=data;this.source=source==="feed"?"网关上报":source==="sample"?"合成演示":"本地导入";
      this.index=data.results.length-1;App.render();
    }catch(e){App.toast(e.message)}
  },
  view(){
    const d=this.data, rows=d?.results||[],i=this.index||0;
    return `<div class="page-head"><div><h2>数据接入与诊断回放</h2><p>隔离分析 · 导入数据不会直接触发派单或设备操作</p></div><div class="actions">
      <button class="btn primary" onclick="Pilot.run('sample')">加载示例</button>
      <label class="btn">导入 JSON<input type="file" hidden accept=".json" onchange="Pilot.run(this.files[0])"></label>
      <button class="btn" onclick="Pilot.run('feed')">读取网关</button></div></div>
      <div class="card"><h3>${d?App.esc(this.source+" · "+d.asset)+" · "+d.count+" 个采样点":"第一步 · 加载示例、导入数据或读取网关"}</h3>
      <p class="note">低于同组中位数 20% 提示断路。同组和目标电流均低于清洁参考的 80% 提示积灰。连续三点才输出判断，缺测或间隔超过一分钟重新累计。阈值仅供演示。</p>
      ${d?`<div class="quality"><b>回放 ${i+1} / ${rows.length}</b><span>数据不足 ${rows.filter(x=>x.label==="数据不足").length} 点</span><span class="badge ${rows[i].decision==="正常"?"green":"yellow"}">${App.esc(rows[i].decision)}</span></div><p>外部模型输出　${App.esc(d.model)}</p><input aria-label="回放采样点" type="range" style="width:100%" min="0" max="${rows.length-1}" value="${i}" onchange="Pilot.index=+this.value;App.render()">
      <div class="table-wrap"><table class="table"><thead><tr><th>采样时刻</th><th>电流 A</th><th>同组中位数 A</th><th>规则</th><th>连续点数</th><th>结论</th></tr></thead><tbody>
      ${rows.slice(Math.max(0,i-9),i+1).reverse().map(r=>`<tr><td>${App.esc(r.ts)}</td><td>${r.current??"—"}</td><td>${r.baseline??"—"}</td><td>${r.label}</td><td>${r.run}</td><td>${r.decision}</td></tr>`).join("")}</tbody></table></div>`:""}
      </div><div class="card mt12"><h3>数据格式与接口</h3><p class="note">POST /api/webhooks/telemetry　·　modelResult 可携带外部模型结论。仅保存最近一批，需另行归档。</p><pre style="white-space:pre-wrap;overflow-wrap:anywhere">${App.esc(JSON.stringify({...this.sample(),samples:this.sample().samples.slice(0,1)},null,2))}</pre></div>`;
  }
};
window.addEventListener("online",()=>Pilot.flush());
if("serviceWorker" in navigator)navigator.serviceWorker.register("/sw.js").catch(()=>{});
