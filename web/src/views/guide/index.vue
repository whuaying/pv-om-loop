<template>
  <div class="app-container pv-page platform-guide">
    <pv-page-header
      title="平台使用说明"
      description="从场站总览到巡检复核与工单闭环，快速了解各模块用途、常用操作和数据边界。"
    >
      <template #actions>
        <el-button type="primary" @click="router.push('/index')">返回运行总览</el-button>
        <el-button @click="router.push('/inspection/gis')">打开巡检指挥台</el-button>
      </template>
    </pv-page-header>

    <section class="guide-hero pv-card">
      <div class="hero-copy">
        <span class="hero-kicker"><PvGlyph name="guide" /> FIELD GUIDE · V4.9</span>
        <h2>先看态势，再核验证据，最后闭环工单</h2>
        <p>平台把运行监测、模拟巡检、缺陷复核和处置记录连在一起。以下步骤适合首次使用，也可按左侧模块直接跳转。</p>
      </div>
      <div class="hero-stats" aria-label="平台流程概览">
        <span><b>01</b>运行态势</span><i />
        <span><b>02</b>任务与证据</span><i />
        <span><b>03</b>处置与复飞</span>
      </div>
    </section>

    <section class="guide-layout">
      <main class="guide-main">
        <pv-panel-card title="推荐上手流程" tag="模拟演练">
          <div class="flow-grid">
            <article v-for="(step, index) in workflow" :key="step.title" class="flow-step">
              <div class="step-index">{{ String(index + 1).padStart(2, '0') }}</div>
              <div class="step-copy">
                <h3>{{ step.title }}</h3>
                <p>{{ step.text }}</p>
                <router-link v-if="step.to" :to="step.to">{{ step.link }}<PvGlyph name="right" /></router-link>
              </div>
            </article>
          </div>
        </pv-panel-card>

        <pv-panel-card title="功能模块" tag="按任务选择入口">
          <div class="module-grid">
            <router-link v-for="module in modules" :key="module.title" class="module-card" :to="module.to">
              <span class="module-icon"><PvGlyph :name="module.icon" /></span>
              <span class="module-copy"><b>{{ module.title }}</b><small>{{ module.text }}</small></span>
              <PvGlyph class="module-arrow" name="jump" />
            </router-link>
          </div>
        </pv-panel-card>

        <pv-panel-card title="常见操作" tag="操作只影响当前演示/业务实例">
          <el-collapse v-model="openFaq" class="guide-faq">
            <el-collapse-item v-for="item in faq" :key="item.title" :name="item.title">
              <template #title><span class="faq-title">{{ item.title }}</span></template>
              <p class="faq-body">{{ item.body }}</p>
            </el-collapse-item>
          </el-collapse>
        </pv-panel-card>
      </main>

      <aside class="guide-aside">
        <pv-panel-card title="角色与权限" tag="服务端校验">
          <div class="role-list">
            <article v-for="role in roles" :key="role.name" class="role-row">
              <span class="role-mark" :class="role.tone"><PvGlyph :name="role.icon" /></span>
              <div><b>{{ role.name }}</b><p>{{ role.description }}</p></div>
            </article>
          </div>
          <p class="pv-note role-note">按钮是否可用由当前账号权限决定；说明页本身对所有已登录角色开放。</p>
        </pv-panel-card>

        <pv-panel-card title="数据与现场边界" tag="请在使用前确认">
          <ul class="boundary-list">
            <li><b>仿真不等于实测</b><span>场景中的故障、积灰、任务进度和多数方阵/道路布局用于流程演示。</span></li>
            <li><b>地形模块是合成场景</b><span>地形跟随与排程使用可复现的合成沙丘，不是现场测绘，也不输出飞控指令。</span></li>
            <li><b>外部数据看来源标记</b><span>天气、遥感、空气质量和历史基线可能来自在线接口、缓存或离线样例；先查看来源与更新时间。</span></li>
            <li><b>影像证据需人工核验</b><span>计划航迹不自动成为影像验收；证据编号、覆盖面积与复飞结果按页面要求登记。</span></li>
          </ul>
          <el-alert class="boundary-alert" type="warning" :closable="false" show-icon>
            请勿将模拟航线、估算坐标或演示结果用于现场导航、飞控、安全决策或结算。
          </el-alert>
        </pv-panel-card>

        <pv-panel-card title="快速帮助">
          <div class="help-links">
            <router-link to="/inspection/weather"><PvGlyph name="sun" />检查天气来源与作业窗口</router-link>
            <router-link to="/system/assets"><PvGlyph name="tree-table" />核对设备台账映射</router-link>
            <router-link to="/analysis/report"><PvGlyph name="documentation" />查看闭环与复飞记录</router-link>
          </div>
        </pv-panel-card>
      </aside>
    </section>
  </div>
</template>

<script setup name="PlatformGuide">
import { useRouter } from 'vue-router'

const router = useRouter()
const openFaq = ref(['发生告警后怎么走完流程？'])

const workflow = [
  { title: '确认场站状态', text: '从运行总览查看今日发电、损失估算、活动告警与待办工单；先确认天气来源和当前演练状态。', to: '/index', link: '查看运行总览' },
  { title: '定位方阵与任务', text: '在巡检指挥台查看方阵状态、地图图层和在飞任务。点选方阵或告警可进入组串监测、任务详情。', to: '/inspection/gis', link: '打开巡检指挥台' },
  { title: '预演排程并确认派发', text: '在智能巡检决策页检查可用设备、天气窗口、任务范围和未覆盖区域；预演结果确认后再模拟派发。', to: '/analysis/decision', link: '打开智能巡检决策' },
  { title: '复核证据并处置', text: '任务完成后在诊断复核页检查证据；确认缺陷后生成工单，按派发、接单、到场、处置和复飞步骤留痕。', to: '/diagnosis/orders', link: '打开工单处置' },
  { title: '查看闭环结果', text: '在分析报告核对缺陷、工单、复飞和电量恢复记录。未完成证据验收的任务不会自动视为现场闭环。', to: '/analysis/report', link: '查看分析报告' }
]

const modules = [
  { title: '运行总览', text: '关键指标、告警、动态与方阵状态', to: '/index', icon: 'dashboard' },
  { title: '巡检指挥台', text: 'GIS 态势、方阵定位与三维工作台', to: '/inspection/gis', icon: 'pv-gis' },
  { title: '天气监测', text: '当前实况、预报、预警和数据源', to: '/inspection/weather', icon: 'sun' },
  { title: '组串监测', text: '电流趋势、组串状态与证据', to: '/inspection/monitor', icon: 'chart' },
  { title: '巡检任务', text: '任务队列、执行进度与设备编组', to: '/inspection/missions', icon: 'pv-drone' },
  { title: '诊断复核', text: '多源线索、缺陷判读与人工确认', to: '/diagnosis/ai', icon: 'pv-ai' },
  { title: '工单处置', text: '责任流转、现场处置和复飞验证', to: '/diagnosis/orders', icon: 'form' },
  { title: '决策与报告', text: '巡检排程、清洗收益与闭环报告', to: '/analysis/decision', icon: 'pv-route' },
  { title: '系统配置', text: '设备台账、数据接入和参数配置', to: '/system/assets', icon: 'system' }
]

const roles = [
  { name: '管理员', tone: 'admin', icon: 'system', description: '管理用户、角色、公告、系统参数与演示控制。' },
  { name: '操作员', tone: 'operator', icon: 'pv-drone', description: '创建任务、确认缺陷、流转工单和同步允许的集成。' },
  { name: '只读用户', tone: 'viewer', icon: 'user', description: '查看运行态势、监测数据和报告，不执行写操作。' },
  { name: '本机演示', tone: 'local', icon: 'guide', description: '本机临时演示身份；仅独立 role-demo 启动器生成，不是固定账号。' }
]

const faq = [
  {
    title: '发生告警后怎么走完流程？',
    body: '先在总览或 GIS 定位对象，再到智能巡检决策页预演任务；确认后模拟派发。任务结束后进行诊断复核和证据登记，确认缺陷后创建工单，完成现场处置与复飞验证，最后在分析报告核对闭环。'
  },
  {
    title: '预演结果为什么显示未覆盖或无法派发？',
    body: '检查可用设备、当前天气窗口、方阵范围、已占用设备和排程结果中的待处理原因。地形模拟会按返航、电量预留和任务优先级计算；如果天气窗口不足或需要复核，系统会阻止确认派发。'
  },
  {
    title: '页面里的天气/遥感数据一定是实时的吗？',
    body: '不一定。外部服务不可用时可能显示缓存或内置样例。查看页面上的来源、状态、更新时间和说明；历史气候基线和遥感辅助图层不能替代站内仪表或现场测绘。'
  },
  {
    title: '如何进入分角色演示？',
    body: '在项目目录运行 start-role-demo.bat，它会启动独立的本机演示服务并生成临时凭据。关闭该进程后，账号和模拟数据失效。普通启动入口不会提供固定的演示密码。'
  },
  {
    title: '地形跟随模块代表真实飞行能力吗？',
    body: '不代表。terrain 原型使用合成沙丘、固定视场/速度等模拟假设；航点是用于页面回放的局部 ENU 坐标，不是飞控指令，也未建模障碍物避让、风漂和真实成像质量。'
  }
]
</script>

<style lang="scss" scoped>
.platform-guide { --guide-accent:var(--el-color-primary); }
.guide-hero {
  display:flex; align-items:flex-end; justify-content:space-between; gap:24px; flex-wrap:wrap;
  margin-bottom:20px; padding:clamp(22px,3vw,34px);
  background:radial-gradient(ellipse at 90% 5%,color-mix(in srgb,var(--guide-accent) 12%,transparent),transparent 24rem),var(--bg-surface);
  border-color:color-mix(in srgb,var(--guide-accent) 18%,var(--border-light));
}
.hero-copy { max-width:760px; }
.hero-kicker { display:inline-flex; align-items:center; gap:8px; color:var(--guide-accent); font-size:12px; font-weight:700; letter-spacing:.09em; }
.hero-kicker :deep(.pv-glyph) { width:16px; height:16px; }
.hero-copy h2 { margin:12px 0 8px; color:var(--text-primary); font-size:clamp(22px,2.5vw,32px); line-height:1.3; letter-spacing:-.025em; }
.hero-copy p { max-width:68ch; margin:0; color:var(--text-secondary); font-size:var(--pv-size); line-height:1.75; }
.hero-stats { display:flex; align-items:center; gap:12px; color:var(--text-secondary); font-size:13px; white-space:nowrap; }
.hero-stats span { display:flex; align-items:center; gap:7px; }
.hero-stats b { color:var(--guide-accent); font:700 12px/1 var(--font-mono); }
.hero-stats i { width:22px; height:1px; background:var(--border-base); }
.guide-layout { display:grid; grid-template-columns:minmax(0,1.65fr) minmax(290px,.85fr); align-items:start; gap:18px; }
.guide-main,.guide-aside { display:grid; gap:18px; min-width:0; }
.flow-grid { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:0; }
.flow-step { position:relative; min-width:0; padding:8px 13px 8px 0; }
.flow-step:not(:last-child):after { content:''; position:absolute; top:23px; right:6px; width:calc(100% - 42px); height:1px; background:var(--border-base); transform:translateX(50%); }
.step-index { position:relative; z-index:1; display:grid; place-items:center; width:32px; height:32px; margin-bottom:13px; border:1px solid color-mix(in srgb,var(--guide-accent) 32%,var(--border-base)); border-radius:10px; background:var(--pv-info-bg); color:var(--guide-accent); font:700 11px/1 var(--font-mono); }
.step-copy h3 { margin:0 0 6px; color:var(--text-primary); font-size:14px; line-height:1.4; }
.step-copy p { margin:0 0 9px; color:var(--text-secondary); font-size:12px; line-height:1.65; }
.step-copy a,.help-links a { display:inline-flex; align-items:center; gap:5px; color:var(--guide-accent); font-size:12px; font-weight:600; }
.step-copy a:hover,.help-links a:hover { text-decoration:underline; text-underline-offset:3px; }
.step-copy a :deep(.pv-glyph) { width:13px; height:13px; }
.module-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; }
.module-card { display:flex; align-items:flex-start; gap:11px; min-width:0; padding:13px; border:1px solid var(--border-lighter); border-radius:var(--radius-lg); background:var(--bg-surface); transition:border-color .16s,background-color .16s,transform .16s; }
.module-card:hover { border-color:color-mix(in srgb,var(--guide-accent) 35%,var(--border-base)); background:var(--bg-surface-2); transform:translateY(-1px); }
.module-icon { display:grid; place-items:center; flex:none; width:34px; height:34px; border-radius:10px; background:var(--pv-info-bg); color:var(--guide-accent); }
.module-icon :deep(.pv-glyph) { width:18px; height:18px; }
.module-copy { display:grid; gap:4px; min-width:0; }
.module-copy b { color:var(--text-primary); font-size:13px; }
.module-copy small { color:var(--text-secondary); font-size:11px; line-height:1.5; }
.module-arrow { flex:none; width:14px; height:14px; margin:1px 0 0 auto; color:var(--text-disabled); }
.role-list { display:grid; gap:2px; }
.role-row { display:flex; gap:11px; padding:11px 0; border-bottom:1px solid var(--border-lighter); }
.role-row:last-child { border-bottom:0; }
.role-mark { display:grid; place-items:center; flex:none; width:30px; height:30px; border-radius:9px; background:var(--bg-surface-2); color:var(--text-secondary); }
.role-mark :deep(.pv-glyph) { width:16px; height:16px; }
.role-mark.admin { color:#a97018; background:var(--pv-warn-bg); }
.role-mark.operator { color:var(--pv-info); background:var(--pv-info-bg); }
.role-mark.local { color:var(--pv-ok); background:var(--pv-ok-bg); }
.role-row b { color:var(--text-primary); font-size:13px; }
.role-row p { margin:3px 0 0; color:var(--text-secondary); font-size:12px; line-height:1.55; }
.role-note { margin-top:10px; font-size:11px; }
.boundary-list { display:grid; gap:12px; margin:0; padding:0; list-style:none; }
.boundary-list li { display:grid; gap:3px; padding-left:11px; border-left:2px solid var(--border-base); }
.boundary-list b { color:var(--text-primary); font-size:12px; }
.boundary-list span { color:var(--text-secondary); font-size:11px; line-height:1.6; }
.boundary-alert { margin-top:14px; }
.boundary-alert :deep(.el-alert__title) { font-size:12px; line-height:1.6; }
.help-links { display:grid; gap:12px; }
.help-links a { color:var(--text-regular); }
.help-links a:hover { color:var(--guide-accent); }
.help-links a :deep(.pv-glyph) { width:16px; height:16px; color:var(--guide-accent); }
.guide-faq :deep(.el-collapse-item__header) { min-height:48px; height:auto; color:var(--text-primary); font-weight:600; line-height:1.45; }
.guide-faq :deep(.el-collapse-item__wrap) { background:transparent; }
.faq-title { padding:10px 0; white-space:normal; }
.faq-body { padding:0 0 15px; color:var(--text-secondary); font-size:13px; line-height:1.8; }

@media(max-width:1180px) {
  .guide-layout { grid-template-columns:minmax(0,1.35fr) minmax(270px,.85fr); }
  .flow-grid { grid-template-columns:repeat(3,minmax(0,1fr)); row-gap:15px; }
  .flow-step:nth-child(3):after { display:none; }
  .module-grid { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
@media(max-width:820px) {
  .guide-layout { grid-template-columns:minmax(0,1fr); }
  .guide-aside { grid-template-columns:repeat(2,minmax(0,1fr)); align-items:start; }
  .guide-aside > :last-child { grid-column:1/-1; }
}
@media(max-width:560px) {
  .guide-hero { padding:19px; }
  .hero-stats { gap:7px; flex-wrap:wrap; white-space:normal; }
  .hero-stats i { width:12px; }
  .flow-grid { grid-template-columns:minmax(0,1fr); gap:0; }
  .flow-step { display:grid; grid-template-columns:34px minmax(0,1fr); gap:11px; padding:8px 0 15px; }
  .flow-step:not(:last-child):after { top:39px; bottom:-1px; left:15px; right:auto; width:1px; height:auto; transform:none; }
  .step-index { margin:0; }
  .module-grid,.guide-aside { grid-template-columns:minmax(0,1fr); }
  .guide-aside > :last-child { grid-column:auto; }
}
@media(prefers-reduced-motion:reduce) { .module-card { transition:none; } .module-card:hover { transform:none; } }
</style>
