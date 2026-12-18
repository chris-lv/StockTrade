<script setup lang="ts">
import { computed,ref,onMounted,onUnmounted,watch } from 'vue'
import {
  LayoutDashboard,ChartCandlestick,Star,ScanSearch,BookOpenText,Bell,Settings2,Search,RefreshCw,ArrowRight,
  Plus,X,ChevronRight,CheckCheck,Clock3,Wallet,ChartNoAxesCombined,Radio,SlidersHorizontal,FileClock,
  Sparkles,Pencil,CheckCircle2,Info,Archive,Cloud,HardDrive,ChevronDown,Check,Microscope,FlaskConical
} from 'lucide-vue-next'
import PriceChart from './PriceChart.vue'
import Settings from './Settings.vue'
import Screen from './Screen.vue'
import Research from './Research.vue'
import Review from './Review.vue'
import BriefReview from './BriefReview.vue'
import Performance from './Performance.vue'
import {
  state as st, send, setupBridge, chart, labels, notice, toast, selected, working, fmt, signed,
  price, pct, amount, tone, stamp, dateText, delta, quoteStatus, type Watched,
  holdings, overview, editFunds, previewFunds, money, signedMoney, ratio, operations, movementPreview
} from './core'
const pages=[
  {id:'home',name:'市场总览',icon:LayoutDashboard},{id:'quote',name:'行情详情',icon:ChartCandlestick},
  {id:'watch',name:'自选与持仓',icon:Star},{id:'screen',name:'条件选股',icon:ScanSearch},
  {id:'research',name:'智能研究',icon:Microscope},{id:'reports',name:'研究简报',icon:BookOpenText},
  {id:'review',name:'策略验证',icon:FlaskConical},{id:'alerts',name:'提醒中心',icon:Bell},
  {id:'settings',name:'偏好设置',icon:Settings2}
]
const page=ref('home')
const title=computed(()=>page.value==='performance'?'资金曲线与交易复盘':pages.find(p=>p.id===page.value)?.name)
const scroll=ref<HTMLElement>(),searchInput=ref<HTMLInputElement>()
const modal=ref(''), search=ref(''), group=ref(''), onlyPositions=ref(false)
const slot=ref('manual'),cloud=ref(false),question=ref(''),rid=ref<number>()
const scheduled=computed(()=>st.value?.config.slots||[])
const enabledCount=computed(()=>scheduled.value.filter(s=>s.enabled).length)
const selectedSlot=computed(()=>scheduled.value.find(s=>s.id===slot.value)||st.value?.manual)
const q=computed(()=>st.value!.quotes)
const coverage=computed(()=>{
  const counts=new Map<string,number>()
  for(const item of Object.values(q.value)){
    const label=item.cached?'本地缓存':item.source
    counts.set(label,(counts.get(label)||0)+1)
  }
  return [...counts].map(([source,n])=>source+' '+n).join(' · ')
})
const done=computed(()=>new Set(st.value?.reports.map(r=>r.task_key).filter(Boolean)))
const unread=computed(()=>st.value?.alerts.filter(a=>!a.seen).length||0)
const items=computed(()=>st.value?.watch||[])
const focusWatch=computed(()=>items.value.find(w=>w.code===selected.value?.code))
const shown=computed(()=>items.value.filter(w=>(!group.value||w.groupname===group.value)&&(!onlyPositions.value||w.shares)))
const positions=computed(()=>items.value.filter(w=>w.shares>0))
const groups=computed(()=>[...new Set(items.value.map(w=>w.groupname))])
// 账户估值始终基于全部持仓，不随当前分组筛选而改变。
const metrics=computed(()=>holdings(positions.value,q.value))
const funds=computed(()=>st.value?.funds??null)
const plan=computed(()=>st.value?.study)
const sellDraft=ref({code:'',before:0,day:'',quantity:''})
function calibrate(w:Watched){
  sellDraft.value={code:w.code,before:w.shares,day:st.value!.at.slice(0,10),quantity:String(w.sellable)}
  modal.value='calibrate'
}
// 摘要只在用户打开时预览，每次重新选择允许出现的字段。
const include=ref({codes:false,shares:false,cost:false,cash:false})
function previewSummary(){
  include.value={codes:false,shares:false,cost:false,cash:false}
  modal.value='summary'
}
const summaryText=computed(()=>{
  const f=include.value
  const lines=['本机手工记录 · '+st.value?.at.slice(0,16).replace('T',' ')+' 北京时间',
    '自选 '+items.value.length+' 只，其中持仓 '+positions.value.length+' 只。']
  if(f.cash&&funds.value)lines.push('可用资金 '+money(funds.value.available)+' 元，录入于 '+stamp(funds.value.updated))
  if(f.codes||f.shares||f.cost)items.value.forEach((w,i)=>{
    const fields=[f.codes?w.code:'标的 '+(i+1)]
    if(f.shares)fields.push('持有 '+w.shares,'可卖参考 '+w.sellable)
    if(f.cost&&w.shares)fields.push('单位成本 '+fmt(w.cost/10000,4)+' 元')
    lines.push(fields.join(' · '))
  })
  lines.push('仅供复核，未列出的字段均未知，请勿沿用其他日期的余额或持仓。')
  return lines.join('\n')
})
const account=computed(()=>overview(funds.value,metrics.value.market))
const draft=ref(editFunds(null,null))
const preview=computed(()=>previewFunds(draft.value))
const estimate=computed(()=>overview(preview.value,metrics.value.market))
const invalidBalance=computed(()=> (estimate.value.other??0)<0)
function configureFunds(){
  draft.value=editFunds(funds.value,metrics.value.market)
  modal.value='funds'
}
function saveFunds(){
  if(!preview.value||invalidBalance.value)return
  send('saveFunds',draft.value)
}
const change=ref({kind:'in' as keyof typeof operations,day:'',code:'',before:0,basis:0,
  amount:'',quantity:'',price:'',fees:'',market:'',version:''})
const changingStock=computed(()=>change.value.kind==='buy'||change.value.kind==='sell')
const changeSeq=ref(0)
const calculation=computed(()=>movementPreview.value?.seq===changeSeq.value?movementPreview.value:undefined)
const after=computed(()=>calculation.value?.item)
function record(kind:keyof typeof operations,w?:Watched){
  if(!funds.value){toast('请先设置本金和可用资金，再记录变动');configureFunds();return}
  change.value={kind,day:st.value!.at.slice(0,10),code:w?.code||'',before:w?.shares??0,basis:w?.cost??0,
    amount:'',quantity:'',price:'',fees:'',market:'',version:funds.value.updated}
  modal.value='movement'
}
// 预览仅接受当前输入对应的回执，旧输入的结果不可用于确认。
watch(change,()=>{
  if(modal.value!=='movement')return
  const d=change.value
  const seq=++changeSeq.value
  if(!d.day||(changingStock.value?(!d.quantity||!d.price||!d.fees||
    (funds.value?.mode==='manual'&&!d.market)):!d.amount))return
  send('previewMovement',{...d,seq})
},{deep:true})
function commitMovement(){
  if(!after.value)return
  changeSeq.value++
  send('recordMovement',change.value)
}
const report=computed(()=>st.value?.reports.find(r=>r.id===rid.value)||st.value?.reports[0])
function selectReport(id:number){
  rid.value=id
  scroll.value?.scrollTo(0,0)
}
// 旧简报只有一段摘要，新简报按自然段展示本机计算的计划与行业依据。
const sections=computed(()=>report.value?.local_text.split('\n\n')||[])
const edit=ref({name:'',code:'',shares:0,cost:0,above:null as number|null,below:null as number|null,loss:null as number|null,groupname:''})
const groupInput=ref<HTMLInputElement>()
const expanded=ref(false), filterGroups=ref(false), activeGroup=ref(-1)
const groupOptions=computed(()=>{
  const all=st.value?.groups||['默认分组']
  const text=edit.value.groupname.trim()
  if(!filterGroups.value||!text)return all
  const matches=all.filter(name=>name.toLowerCase().includes(text.toLowerCase()))
  return all.includes(text)?matches:[text,...matches]
})
function openGroups(typing=false){
  expanded.value=true
  filterGroups.value=typing
  activeGroup.value=-1
}
function pickGroup(name:string){
  edit.value.groupname=name
  expanded.value=false
}
function toggleGroups(){
  if(expanded.value){expanded.value=false;return}
  groupInput.value?.focus()
  openGroups()
}
function groupKey(e:KeyboardEvent){
  if(e.isComposing||e.keyCode===229){e.stopPropagation();return}
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
    e.preventDefault()
    if(!expanded.value)openGroups()
    const count=groupOptions.value.length
    activeGroup.value=e.key==='ArrowDown'?(activeGroup.value+1)%count:
      activeGroup.value<=0?count-1:activeGroup.value-1
    document.getElementById('group-'+activeGroup.value)?.scrollIntoView({block:'nearest'})
  }else if(expanded.value&&(e.key==='Escape'||e.key==='Enter')){
    e.preventDefault()
    e.stopPropagation()
    if(e.key==='Enter')pickGroup(groupOptions.value[activeGroup.value]||edit.value.groupname.trim()||'默认分组')
    expanded.value=false
  }
}
const names=computed(()=>st.value?.providers||{})
const target=ref('')
const pending=computed(()=>st.value?.busy.some(k=>k==='manual'||k.startsWith('ai.')))
const qday=computed(()=>st.value?.at.slice(0,10))
const isIndex=computed(()=>!!labels[chart.value?.code||''])
const homeDone=(id:string)=>done.value.has(qday.value+':'+id)
function nav(id:string,code=''){
  target.value=code
  page.value=id
  if(scroll.value)scroll.value.scrollTop=0
  if(id==='home'&&!st.value?.indices.includes(chart.value?.code||''))send('chart',{code:'000001.SH'})
}
function inspect(code:string){
  send('chart',{code})
  nav('quote')
}
function query(){
  const raw=search.value.trim()
  if(!raw)return
  const value=Object.values(q.value).find(x=>x.name===raw)?.code||raw
  if(!/^([a-z]{2}\.?)?\d{6}(\.[a-z]{2})?$/i.test(value))return toast('输入六位代码，或在条件选股中按名称查询','error')
  inspect(value);search.value=''
}
function key(e:KeyboardEvent){
  if(e.key==='Escape')modal.value=''
  if(e.key==='/'&&!modal.value&&!(e.target instanceof HTMLInputElement||e.target instanceof HTMLTextAreaElement)){
    e.preventDefault();searchInput.value?.focus()
  }
}
function editor(w?:Watched){
  const item=w||selected.value
  if(!item)return
  edit.value={name:item.name,code:item.code,shares:w?.shares||0,cost:(w?.cost||0)/10000,
      above:w?.above?w.above/10000:null,below:w?.below?w.below/10000:null,
      loss:w?.loss||null,groupname:w?.groupname||'默认分组'}
  expanded.value=false
  modal.value='watch'
}
function compose(id?:string){
  const time=st.value!.at.slice(11,16)
  const kind=time<'09:30'?'open':time<'11:30'?'morning':time<'13:00'?'midday':time<'15:00'?'afternoon':'close'
  // 定时列表可以为空，即时简报始终可用。
  const matching=scheduled.value.filter(s=>s.kind===kind)
  slot.value=id||matching.find(s=>s.time>=time)?.id||matching.at(-1)?.id||st.value!.manual.id
  question.value='';cloud.value=false;modal.value='report'
}
function generate(){
  send('report',{slot:slot.value,cloud:cloud.value,question:cloud.value?question.value:''})
  rid.value=undefined;modal.value=''
  nav('reports')
}
watch(groups,()=>{if(!groups.value.includes(group.value))group.value=''})
onMounted(()=>{
  window.addEventListener('keydown',key)
  setupBridge(name=>{
    if(name==='savedWatch'){
      modal.value='';group.value='';onlyPositions.value=false;nav('watch')
    }
    if(name==='savedFunds'||name==='recorded'||name==='calibrated')modal.value=''
  })
})
onUnmounted(()=>window.removeEventListener('keydown',key))
</script>

<template>
 <div class="app" v-if="st" :style="{'--rise':st.config.chartStyle.colors.rise,'--fall':st.config.chartStyle.colors.fall,
   '--strategy-line':st.config.chartStyle.colors.strategy,'--benchmark-line':st.config.chartStyle.colors.benchmark,
   '--close-line':st.config.chartStyle.follow?'var(--teal)':st.config.chartStyle.colors.close}">
  <aside>
    <div class="brand"><div class="logo"><ChartCandlestick :size="23" :stroke-width="2.3"/></div>StockTrade</div>
    <nav>
      <template v-for="(p,i) in pages" :key="p.id">
        <small v-if="i===0||i===3||i===7">{{i===0?'我的市场':i===3?'研究工具':'系统'}}</small>
        <button :class="{current:p.id===page||(page==='performance'&&p.id==='watch')}" @click="nav(p.id)">
          <component :is="p.icon" :size="18"/>{{p.name}}<em v-if="p.id==='alerts'&&unread">{{unread}}</em>
        </button>
      </template>
    </nav>
    <div class="aside-foot">
      <div class="row"><HardDrive :size="15"/>本机 · v{{st.version}}</div>
      <div class="row"><i class="dot" :class="{on:st.config.auto}"></i>{{st.config.auto?'自动刷新 · '+st.config.interval+' 秒':'手动刷新'}}</div>
    </div>
  </aside>
  <main ref="scroll">
    <header>
      <div><h1>{{title}}</h1><div class="row meta">{{dateText(st.at)}}<span class="phase"><i class="dot" :class="{on:st.phase==='连续竞价'}"></i>{{st.phase}}</span></div></div>
      <div class="row actions">
        <form class="search" @submit.prevent="query">
          <Search :size="17"/><input ref="searchInput" v-model="search" maxlength="24" placeholder="输入股票或 ETF 代码"/><kbd>/</kbd>
        </form>
        <button class="icon square" aria-label="刷新行情" title="刷新行情快照" :disabled="working('quotes')" @click="send('refresh')"><RefreshCw :size="17" :class="{spin:working('quotes')}"/></button>
        <button class="icon square" aria-label="提醒中心" @click="nav('alerts')"><Bell :size="17"/><i v-if="unread" class="unread"></i></button>
        <button class="primary" @click="compose()"><Sparkles :size="16"/>生成简报</button>
      </div>
    </header>
    <div class="content" :key="page">
      <div class="tip warn" v-if="st.warning||st.phase==='日历待更新'"><Info :size="16"/>{{st.warning||'当前年份的交易日历尚未更新，自动任务暂停。请在偏好设置中更新。'}}</div>

      <template v-if="page==='home'">
        <article class="panel today">
          <div class="between wrap">
            <div class="row wrap">
              <h2 class="row"><Radio :size="18"/>今日操作计划</h2>
              <button class="badge" @click="nav('settings')" title="在行情与数据中设置自动刷新">{{st.config.auto?'自动盯盘':'手动刷新'}} · 5 分钟复核</button>
            </div>
            <div class="row wrap">
              <button class="text" v-if="plan" @click="rid=plan.id;nav('reports')">查看依据</button>
              <button class="secondary" @click="nav('watch')"><Wallet :size="16"/>仓位与资金</button>
              <button class="primary" :disabled="pending" @click="compose()">{{pending?'正在生成…':plan?'重新生成':'生成计划'}}</button>
            </div>
          </div>
          <template v-if="plan">
            <div class="row wrap plan-note">
              <b>{{plan.decision}}</b><span>{{plan.title}} · {{stamp(plan.created)}}</span>
              <span>新仓复核 {{plan.day||'日期待确认'}} {{plan.start}}–{{plan.end}}</span>
            </div>
            <div v-for="r in plan.items" :key="r.code" class="plan-row">
              <button @click="inspect(r.code)"><b>{{r.name}}</b><small>{{r.side==='buy'?'候选':'持仓'}} · {{r.code}}</small></button>
              <div v-if="r.side==='buy'"><b>{{price(r.low)}} – {{price(r.high)}}</b><small>计划上限 {{r.qty}} {{r.unit}}</small></div>
              <div v-else><b>可卖参考 {{r.available}} {{r.unit}}</b><small>生成时参考价 {{price(r.price)}}</small>
                <small v-if="r.signal">{{r.available?'触线复核上限 '+r.exitLimit+' '+r.unit:'暂无可卖量'}}</small></div>
              <div>止损 {{price(r.stop)}}<small>止盈 {{price(r.gain)}}</small></div>
              <div :class="{trigger:r.signal}">{{r.status}}<small>现价 {{price(q[r.code]?.price)}} · {{quoteStatus(q[r.code])}}</small></div>
              <button class="text" @click="send('track',{id:plan.id,code:r.code,ignore:!r.ignored})">{{r.ignored?'恢复':'忽略'}}</button>
            </div>
            <p v-if="plan.items.length" class="small">数量为生成时估算。候选须在区间内保持 5 分钟且较前 5 分钟放量，人工核对后再决定。仅提醒，不下单。</p>
          </template>
          <p v-else class="plan-note">生成简报后，这里显示持仓风险线、候选区间和复核状态。{{funds?'按已录入的资金和风险预算估算数量。':'在「仓位与资金」录入本金和可用余额后可测算数量。'}}</p>
          <div class="row wrap small muted plan-data">
            <span v-if="coverage" title="当前指数、自选及计划标的的快照数量">快照来源　{{coverage}}</span>
            <button class="text" @click="nav('screen')">日线池 {{st.poolDay||'未同步'}} <ChevronRight :size="14"/></button>
            <span v-if="st.poolDay!==st.poolTarget">目标 {{st.poolTarget||'待核对日历'}} · {{working('bao')?'同步中':st.syncNote||'未齐，旧日线不参与新计划'}}</span>
            <button v-if="st.calendarNeed" class="text" @click="nav('settings','data')">{{st.calendarEnd==='未确认'?'交易日历待更新':'日历至 '+st.calendarEnd+' · 后续待核对'}}</button>
          </div>
        </article>
        <div class="indices">
          <button v-for="c in st.indices" :key="c" class="index" :class="{picked:chart?.code===c}" @click="send('chart',{code:c})">
            <div class="between"><h3>{{q[c]?.name||labels[c]}}</h3><span class="tiny muted">{{c}}</span></div>
            <div class="between"><strong>{{price(q[c]?.price)}}</strong><b class="change" :class="tone(q[c]?.pct)">{{pct(q[c]?.pct)}}</b></div>
            <div class="between tiny muted wrap"><span>{{q[c]?.source||'—'}} · {{!q[c]&&working('quotes')?'读取中':quoteStatus(q[c])}}</span><span>{{q[c]?.time.slice(11,19)}}</span></div>
            <div class="between tiny muted"><span>成交额</span><span>{{amount(q[c]?.amount)}}</span></div>
          </button>
        </div>
        <div class="dashboard">
          <PriceChart @settings="nav('settings','chart')"/>
          <article class="panel timeline">
            <div class="between"><h2 class="row"><Clock3 :size="17"/>交易日简报</h2><button class="icon" @click="nav('settings')" title="定时设置"><SlidersHorizontal :size="17"/></button></div>
            <p class="small muted">{{st.config.schedule?'已启用 '+enabledCount+' 个时段':'自动生成未开启'}} · 北京时间</p>
            <div class="slots" v-if="scheduled.length">
              <button v-for="s in scheduled" :key="s.id" @click="compose(s.id)" :title="'手动生成 · '+s.name">
                <span class="time">{{s.time}}</span><i :class="{enabled:s.enabled&&st.config.schedule,done:homeDone(s.id)}"></i>
                <b>{{s.name}}</b><span class="tiny" v-if="homeDone(s.id)">已生成</span>
                <span class="tiny" v-else-if="!s.enabled">已停用</span><ChevronRight v-else :size="14"/>
              </button>
            </div>
            <div class="empty" v-else>
              <p>暂无定时时段，仍可手动生成简报。</p>
              <button class="secondary" @click="nav('settings')"><Plus :size="15"/>设置定时简报</button>
            </div>
            <button class="soft" @click="nav('reports')"><BookOpenText :size="16"/>查看简报记录 <ArrowRight :size="15"/></button>
          </article>
        </div>
        <div class="dashboard lower">
          <article class="panel">
            <div class="between header"><h2>更多指数</h2><span class="muted small">最近快照 · 北京时间</span></div>
            <table><thead><tr><th>指数</th><th>最新点位</th><th>涨跌幅</th><th>成交额</th><th>报价时间</th></tr></thead>
              <tbody><tr v-for="c in Object.keys(labels).slice(4)" :key="c" @click="inspect(c)">
                <td><b>{{labels[c]}}</b></td><td>{{price(q[c]?.price)}}</td><td :class="tone(q[c]?.pct)">{{pct(q[c]?.pct)}}</td>
                <td>{{amount(q[c]?.amount)}}</td><td class="muted">{{stamp(q[c]?.time)}}<small>{{q[c]?.source}} {{quoteStatus(q[c])}}</small></td>
              </tr></tbody>
            </table>
          </article>
          <article class="panel">
            <div class="between"><h2 class="row"><Star :size="17"/>我的自选</h2><button class="text" @click="nav('watch')">全部 <ChevronRight :size="14"/></button></div>
            <div v-if="!items.length" class="empty"><ChartNoAxesCombined :size="30"/><p>添加股票或 ETF，跟踪价格与风险。</p>
              <button class="secondary" @click="searchInput?.focus()"><Plus :size="15"/>查找标的</button>
            </div>
            <button v-for="w in items.slice(0,5)" :key="w.code" class="listrow between" @click="inspect(w.code)">
              <b>{{w.name}}</b><span :class="tone(q[w.code]?.pct)">{{pct(q[w.code]?.pct)}}</span></button>
          </article>
        </div>
      </template>

      <template v-if="page==='quote'">
        <div class="between">
          <div class="row"><button class="plain" @click="nav('home')">市场总览</button><ChevronRight :size="14"/>{{chart?.code}}</div>
          <div v-if="!isIndex" class="row">
            <button class="soft" :disabled="!chart" @click="nav('research',chart?.code)"><Microscope :size="16"/>个股诊断</button>
            <button class="primary" :disabled="!selected" @click="editor(focusWatch)"><Star :size="15"/>{{focusWatch?'编辑持仓与提醒':'加入自选'}}</button>
          </div>
        </div>
        <div class="dashboard detail"><PriceChart @settings="nav('settings','chart')"/>
          <article class="panel stack">
            <h2 class="row"><Radio :size="17"/>行情快照</h2>
            <template v-if="selected">
              <div class="between"><strong class="big" :class="tone(selected.pct)">{{price(selected.price)}}</strong><b :class="tone(selected.pct)">{{pct(selected.pct)}}</b></div>
              <div class="stats">
                <div v-for="(val,key) in {'今开':price(Math.round((selected.open||0)*10000)||null),'昨收':price(selected.prev||null),'最高':price(Math.round((selected.high||0)*10000)||null),'最低':price(Math.round((selected.low||0)*10000)||null),'成交额':amount(selected.amount),'涨跌额':delta(selected)}" :key="key">
                  <p>{{key}}</p><b>{{val}}</b></div>
              </div>
              <p>{{selected.source}} · {{quoteStatus(selected)}}<br>报价 {{stamp(selected.time)}}<br>接收 {{stamp(selected.received)}}</p>
            </template>
            <p v-else>正在查询或暂无有效报价，请核对证券代码。</p>
          </article>
        </div>
        <div class="tip">输入代码可查询股票及 ETF，例如 600519、000001、510300 或 920002.BJ。上证指数请使用 000001.SH。图中成交量单位为手。</div>
      </template>

      <template v-if="page==='watch'">
        <article class="panel portfolio stack">
          <div class="between wrap">
            <div class="row wrap">
              <h2 class="row"><Wallet :size="18"/>账户概览</h2>
              <span class="badge">{{funds?(funds.mode==='manual'?'券商快照':'持仓估算'):'未设置资金'}}</span>
              <span v-if="funds" class="muted small">资金录入于 {{funds.updated.slice(0,16).replace('T',' ')}}</span>
            </div>
            <div class="row wrap">
              <button class="text" @click="previewSummary">脱敏摘要</button>
              <button class="secondary" @click="record('in')">资金转入</button>
              <button class="secondary" @click="record('out')">资金转出</button>
              <button class="primary" @click="configureFunds"><SlidersHorizontal :size="16"/>仓位设置</button>
            </div>
          </div>
          <div class="account-grid">
            <div><p>总资产（元）</p><strong>{{money(account.assets)}}</strong><p>本金 {{money(funds?.principal)}}</p></div>
            <div><p>持仓市值（元）</p><strong>{{money(account.market)}}</strong><p>仓位 {{ratio(account.weight)}}</p></div>
            <div><p>可用资金（元）</p><strong>{{money(funds?.available)}}</strong><p>冻结及其他 {{money(account.other)}}</p></div>
            <div><p>账户盈亏（元）</p><strong :class="tone(account.profit)">{{signedMoney(account.profit)}}</strong>
              <p>相对本金 <span :class="tone(account.returns)">{{pct(account.returns)}}</span></p></div>
          </div>
          <div class="allocation" v-if="funds&&account.assets&&account.weight!=null">
            <div class="allocation-bar" aria-hidden="true">
              <i :style="{width:account.weight+'%'}"></i>
              <i :style="{width:(funds.available/account.assets)*100+'%'}"></i>
            </div>
            <div class="row wrap small muted">
              <span>持仓 {{ratio(account.weight)}}</span>
              <span>可用 {{ratio(funds.available/account.assets*100)}}</span>
              <span>冻结及其他 {{ratio((account.other??0)/account.assets*100)}}</span>
            </div>
          </div>
          <p v-if="!funds">先在仓位设置填写当前本金和可用资金，或录入券商账户快照。之后可记录资金转入、转出和实际成交。</p>
          <p v-else-if="funds.mode==='manual'">以上为手填快照，不随行情变化。下方为本地持仓，估算市值 {{money(metrics.market)}} 元。</p>
          <p v-else>持仓市值随报价变化。补仓和减仓会同步现金，编辑持仓快照只校准数量和成本。</p>
          <div class="between wrap ledger-actions">
            <div class="row"><button class="soft" @click="modal='buy'">建仓 / 补仓</button>
              <button class="soft" @click="modal='sell'">减仓</button></div>
            <div class="row wrap">
              <span class="small muted">按实际转账和成交手动记账 · 不连接券商</span>
              <button class="soft" @click="nav('performance')"><ChartNoAxesCombined :size="16"/>资金曲线与交易复盘</button>
            </div>
          </div>
          <details class="ledger">
            <summary>资金与成交记录 · 最近 {{st.movements.length}} 笔</summary>
            <p v-if="!st.movements.length">尚未记录变动。只调整仓位设置或编辑持仓不会新增流水。</p>
            <div v-for="m in st.movements" :key="m.time" class="between wrap">
              <div><b>{{operations[m.kind]}} {{m.name}}</b> <span class="muted small">{{m.day}}</span>
                <p v-if="m.code">{{m.code}} · {{m.quantity}} × {{price(m.price)}} 元 · 费用 {{money(m.fees)}} 元
                  <span v-if="m.realized!=null"> · 已实现盈亏约 {{signedMoney(m.realized)}} 元</span></p>
              </div>
              <div><b>{{signedMoney(m.cash)}} 元</b><p>变动后可用 {{money(m.available)}} 元</p></div>
            </div>
          </details>
        </article>
        <div v-if="metrics.missing||metrics.reference" class="tip warn"><Info :size="16"/>
          <span><template v-if="metrics.missing">{{metrics.missing}} 只持仓缺少有效报价，暂停汇总本地持仓市值及浮动盈亏。</template>
          <template v-if="metrics.reference">{{metrics.reference}} 只使用参考或延迟报价，请核对行情时间。</template></span>
        </div>
        <article class="panel">
          <div class="between header wrap">
            <div class="row"><h2>自选 {{items.length}} · 持仓 {{positions.length}}</h2>
              <span class="muted">浮动盈亏 <b :class="tone(metrics.pnl)">{{signedMoney(metrics.pnl)}}</b> 元</span></div>
            <span class="small muted">{{st.config.auto?'交易时段自动检查提醒':'持续盯盘请在偏好设置中开启自动刷新'}}</span>
          </div>
          <div class="between header"><div class="row">
            <select v-model="group" aria-label="筛选分组"><option value="">全部分组</option><option v-for="g in groups" :key="g" :value="g">{{g}}</option></select>
            <label class="row"><input type="checkbox" v-model="onlyPositions"/>仅看持仓</label>
          </div>
          <button class="secondary" @click="searchInput?.focus()"><Plus :size="16"/>搜索添加</button></div>
          <div v-if="shown.length" class="watch-table"><table><thead><tr><th>标的 / 分组</th><th>现价 / 涨跌</th><th>数量 / 成本</th><th>浮动盈亏</th><th>上穿 / 下穿</th><th>行情时间</th><th>操作</th></tr></thead>
            <tbody><tr v-for="w in shown" :key="w.code" @click="inspect(w.code)">
              <td><b>{{w.name}}</b><small>{{w.code}} · {{w.groupname}}</small></td>
              <td>{{price(q[w.code]?.price)}}<small :class="tone(q[w.code]?.pct)">{{pct(q[w.code]?.pct)}}</small></td>
              <td>{{w.shares||'—'}}<small>{{w.cost?fmt(w.cost/10000,4):'—'}}</small>
                <button class="text small" v-if="w.shares" @click.stop="calibrate(w)">可卖 {{w.sellable}} · {{w.manualFree?'已校准':'校准'}}</button></td>
              <td v-if="w.shares&&q[w.code]" :class="tone(q[w.code].price-w.cost)">
                {{signed((q[w.code].price-w.cost)*w.shares/10000)}}<small>{{pct((q[w.code].price/w.cost-1)*100)}}</small>
              </td><td v-else>—</td>
              <td>{{price(w.above)}} / {{price(w.below)}}<small v-if="w.loss">亏损 {{w.loss}}%</small></td>
              <td>{{stamp(q[w.code]?.time)}}<small>{{q[w.code]?.source}} {{quoteStatus(q[w.code])}}</small></td>
              <td><div class="end gap">
                <button class="text" @click.stop="record('buy',w)">{{w.shares?'补仓':'建仓'}}</button>
                <button class="text" v-if="w.shares" @click.stop="record('sell',w)">减仓</button>
                <button class="text" @click.stop="editor(w)"><Pencil :size="14"/>编辑</button>
              </div></td>
            </tr></tbody>
          </table></div>
          <div class="empty" v-else><Wallet :size="34"/><h3>当前列表还没有标的</h3>
            <p>在顶部搜索代码，进入行情详情后加入自选，可同时录入持仓和价格提醒。</p>
          </div>
        </article>
      </template>
      <Performance v-if="page==='performance'" @back="nav('watch')" @configure="configureFunds"/>
      <Screen v-if="page==='screen'" @inspect="inspect"/>
      <Research v-if="page==='research'" :initial="target" @inspect="inspect" @navigate="nav"/>
      <Review v-if="page==='review'" :initial="target" @navigate="nav"/>
      <Settings v-if="page==='settings'" :initial="target"/>

      <template v-if="page==='reports'">
        <div class="between">
          <div class="row"><span class="badge">{{ names[st.config.provider] }}</span><span class="muted">最近 60 份 · 保存在本机</span></div>
          <button class="secondary" @click="nav('settings')"><Clock3 :size="16"/>定时设置</button>
        </div>
        <div v-if="pending" class="tip"><RefreshCw class="spin" :size="16"/>正在获取快照或生成 AI 解读，离开本页后会继续处理。</div>
        <div class="report-layout" v-if="report">
          <article class="panel history">
            <button v-for="r in st.reports" :key="r.id" :class="{chosen:r.id===report.id}" @click="selectReport(r.id)">
              <div class="between"><b>{{r.title}}</b><span class="tiny">{{r.task_key?'定时':'手动'}}</span></div>
              <p>{{stamp(r.created)}} · {{r.status}}</p>
            </button>
          </article>
          <article class="panel article stack" :key="report.id">
            <h2>{{report.title}}</h2>
            <div class="row muted wrap">{{report.created.slice(0,19).replace('T',' ')}} <span class="badge">{{ report.source }}</span></div>
            <BriefReview v-if="report.study" :study="report.study" @select="selectReport"/>
            <details v-if="report.study" class="study-log">
              <summary>计划留档 #{{report.id}} · {{report.study.items.length}} 项 · 查看原始条件</summary>
              <p>复核 {{report.study.day||'待核对'}} {{report.study.start}}–{{report.study.end}} · 单笔预算 {{report.study.settings.risk}}% · 单只上限 {{report.study.settings.single}}%</p>
              <p v-for="r in report.study.items" :key="r.code">{{r.name}} · {{r.reason}} ·
                {{r.side==='hold'?'可卖参考':'新仓上限'}} {{r.qty}} {{r.unit}} · 止损 {{price(r.stop)}} · 止盈 {{price(r.gain)}}</p>
              <p>生成时快照，后续成交、校准和提醒不会改写本记录。</p>
            </details>
            <h3>本地摘要</h3><p class="copy">{{sections[0]}}</p>
            <section v-for="(part,i) in sections.slice(1)" :key="i" class="research-block">
              <h3>{{part.split('\n')[0]}}</h3>
              <p v-for="(line,j) in part.split('\n').slice(1)" :key="j">{{line}}</p>
            </section>
            <div v-if="sections.length>1" class="tip warn">按报告时点估算，可卖量请以券商为准。普通 A 股和境内股票 ETF 当日买入通常下一交易日才可卖，价格跳空时可能超出预算。仅供研究，不会下单。</div>
            <div class="tip warn" v-if="report.note">{{report.note}}</div>
            <template v-if="report.analysis"><h3 class="row"><Sparkles :size="16"/>AI 研究建议</h3><p class="copy">{{report.analysis}}</p></template>
            <details :open="sections.length===1"><summary>行情、筛选和计算依据</summary><p class="evidence">{{report.context}}</p></details>
            <p>报告保留生成时的行情、已同步的 BaoStock 日线和本机记录。执行前请核对报价来源和时间。</p>
          </article>
        </div>
        <article v-else class="panel empty tall">
          <FileClock :size="34"/><h2>从第一份市场简报开始</h2>
          <p>按时段整理指数、自选和持仓，支持本地生成或追加 AI 解读。</p>
          <button class="primary" @click="compose()"><Plus :size="16"/>生成简报</button>
        </article>
      </template>
      <template v-if="page==='alerts'">
        <article class="panel">
          <div class="between header"><h2>价格与风险提醒</h2><button :disabled="!unread" class="secondary" @click="send('seen')"><CheckCheck :size="16"/>全部已读</button></div>
          <div class="empty tall" v-if="!st.alerts.length"><Bell :size="30"/><h3>还没有触发记录</h3>
            <p>在自选与持仓中设置价格或亏损阈值，再启用交易时段自动刷新。</p>
            <button class="secondary" @click="nav('watch')">查看自选股</button></div>
          <button v-for="r in st.alerts" :key="r.id" class="listrow between" @click="inspect(r.code)">
            <div class="row"><i class="dot" :class="{on:!r.seen}"/>{{r.text}}</div><span class="muted">{{stamp(r.time)}}</span>
          </button>
        </article>
        <div class="tip">价格穿越用相邻有效报价，中断超过 3 分钟重建基线。计划按连续竞价时的有效快照复核，同一标的同类计划提醒间隔 {{st.config.cooldown}} 分钟。休眠或数据延迟可能漏报。</div>
      </template>
    </div>
  </main>

  <div v-if="modal" class="shade" @click.self="modal=''">
    <section class="dialog panel stack" role="dialog" aria-modal="true">
      <div class="between"><h2>{{modal==='calibrate'?'校准当日可卖数量':modal==='summary'?'脱敏摘要预览':
        modal==='buy'?'建仓 / 补仓 · 选择标的':modal==='sell'?'减仓 · 选择持仓':
        modal==='report'?'生成研究简报':modal==='funds'?'仓位设置':modal==='movement'?
        (change.kind==='buy'&&!change.before?'建仓':operations[change.kind])+(change.code?' · '+change.code:''):edit.name+' · '+edit.code}}</h2><button class="icon" @click="modal=''"><X :size="19"/></button></div>
      <template v-if="modal==='buy'||modal==='sell'">
        <button v-for="w in (modal==='buy'?items:positions)" :key="w.code" class="listrow between"
          @click="record(modal==='buy'?'buy':'sell',w)"><b>{{w.name}} · {{w.code}}</b>持有 {{w.shares}} · 可卖参考 {{w.sellable}} <ChevronRight :size="15"/></button>
        <p v-if="modal==='sell'&&!positions.length">暂无持仓，请先按券商记录校准持仓。</p>
        <button class="soft" @click="modal='';searchInput?.focus()">搜索代码添加标的</button>
      </template>
      <template v-else-if="modal==='summary'">
        <p>默认只显示数量统计。按需选择字段，检查内容后手动复制。摘要仅在本机预览。</p>
        <div class="row wrap">
          <label class="row"><input type="checkbox" v-model="include.codes"/>代码</label>
          <label class="row"><input type="checkbox" v-model="include.shares"/>持仓与可卖</label>
          <label class="row"><input type="checkbox" v-model="include.cost"/>成本</label>
          <label class="row"><input type="checkbox" v-model="include.cash" :disabled="!funds"/>可用资金</label>
        </div>
        <textarea rows="8" readonly :value="summaryText" @focus="($event.target as HTMLTextAreaElement).select()" aria-label="本机摘要"></textarea>
        <p>点击文本可全选，使用 ⌘C 或 Ctrl+C 复制。持仓和成本等细节可能暴露账户信息。</p>
      </template>
      <form class="stack" v-else-if="modal==='calibrate'" @submit.prevent="send('calibrate',sellDraft)">
        <p>{{sellDraft.code}} · 持有 {{sellDraft.before}} · 仅 {{sellDraft.day}} 有效</p>
        <label>券商可卖数量（股 / 份）<input v-model.trim="sellDraft.quantity" inputmode="numeric" name="sellable" placeholder="留空恢复自动估算"/></label>
        <p>0 表示无可卖量，留空恢复按本机当日买入估算。仅更新参考值，不改变持仓和资金。</p>
        <button class="primary" type="submit">保存可卖数量</button>
      </form>
      <form class="stack" v-else-if="modal==='watch'" @submit.prevent="send('saveWatch',edit)">
        <div class="group-picker">
          <label for="group-input">自选分组</label>
          <div class="group-field">
            <input id="group-input" ref="groupInput" v-model="edit.groupname" maxlength="20"
              role="combobox" aria-controls="group-list" :aria-expanded="expanded" aria-autocomplete="list"
              :aria-activedescendant="expanded&&activeGroup>=0?'group-'+activeGroup:undefined"
              autocomplete="off" placeholder="选择已有分组，或输入新名称"
              @focus="openGroups();groupInput?.select()" @click="!expanded&&openGroups()"
              @input="openGroups(true)" @keydown="groupKey" @blur="expanded=false"/>
            <button type="button" class="icon" tabindex="-1" :aria-label="expanded?'收起分组列表':'展开分组列表'" @mousedown.prevent @click="toggleGroups">
              <ChevronDown :size="17" :class="{rotate:expanded}"/>
            </button>
            <div class="group-menu" id="group-list" role="listbox" v-if="expanded">
              <button v-for="(g,i) in groupOptions" type="button" role="option" :id="'group-'+i" :key="g"
                tabindex="-1" :aria-selected="edit.groupname.trim()===g" :class="{highlight:activeGroup===i}"
                @mousedown.prevent @click="pickGroup(g)">
                <span v-if="!st.groups.includes(g)" class="row"><Plus :size="15"/>保存时新建「{{g}}」</span>
                <template v-else>{{g}}<Check v-if="edit.groupname.trim()===g" :size="16"/></template>
              </button>
            </div>
          </div>
          <p class="small">{{edit.groupname.trim()&&!st.groups.includes(edit.groupname.trim())?'保存时自动新建此分组':'可直接输入新名称，留空使用默认分组'}}</p>
        </div>
        <div class="row fields">
          <label>持有数量（股 / 份）<input v-model.number="edit.shares" type="number" min="0" step="1" placeholder="0 表示仅自选"/></label>
          <label>单位成本（元）<input v-model.number="edit.cost" type="number" min="0" step="0.0001" :required="edit.shares>0"/></label>
        </div>
        <h3>穿越条件 · 留空关闭</h3>
        <div class="row fields">
          <label>向上突破（元）<input v-model.number="edit.above" type="number" min="0.0001" step="0.0001"/></label>
          <label>向下跌破（元）<input v-model.number="edit.below" type="number" min="0.0001" step="0.0001"/></label>
          <label>成本亏损（%）<input v-model.number="edit.loss" type="number" min="0.01" max="99.99" step="0.01" :disabled="!edit.shares"/></label>
        </div>
        <div class="tip">这里校准本地持仓快照，不改变可用资金。要同步现金，请在自选列表使用建仓、补仓或减仓。</div>
        <div class="between">
          <button type="button" class="plain" v-if="items.some(w=>w.code===edit.code&&!w.shares)" @click="modal='archive'"><Archive :size="15"/>移出自选</button>
          <span v-else></span>
          <button class="primary" type="submit">保存自选与持仓</button>
        </div>
      </form>
      <form class="stack" v-else-if="modal==='movement'" @submit.prevent="commitMovement">
        <div class="row fields">
          <label>{{changingStock?'成交':'转账'}}日期<input type="date" name="day" v-model="change.day" :max="qday" required/></label>
          <label v-if="!changingStock">实际金额（元）<input name="amount" v-model.trim="change.amount" inputmode="decimal" required placeholder="请输入正数"/></label>
          <label v-else>成交数量（股 / 份）<input name="quantity" v-model.trim="change.quantity" inputmode="numeric" required :placeholder="'现持有 '+change.before"/></label>
        </div>
        <template v-if="changingStock">
          <div class="row fields">
            <label>成交均价（元）<input name="price" v-model.trim="change.price" inputmode="decimal" required placeholder="最多四位小数"/></label>
            <label>实际总费用（元）<input name="fees" v-model.trim="change.fees" inputmode="decimal" required placeholder="佣金、税费合计，无则填 0"/></label>
          </div>
          <label v-if="funds?.mode==='manual'">成交后账户总市值（元）<input name="market" v-model.trim="change.market" inputmode="decimal" required placeholder="按券商快照填写全部证券的市值"/></label>
        </template>
        <p v-if="changingStock">可用 {{money(funds?.available)}} 元。{{change.kind==='buy'?'买入费用计入加权成本。':'卖出扣费后回款，剩余单位成本不变，清仓后保留自选。'}}</p>
        <p v-else>可用 {{money(funds?.available)}} 元。转账等额调整可用资金和净投入本金，保持账户盈亏不变。</p>
        <div v-if="after" class="fund-preview">
          <div><p>现金变动</p><b>{{signedMoney(after.cash)}}</b></div>
          <div><p>可用余额</p><b>{{money(after.available)}}</b></div>
          <div><p>净投入本金</p><b>{{money(after.principal)}}</b></div>
          <template v-if="changingStock">
            <div><p>持有数量</p><b>{{after.before}} → {{after.shares}}</b></div>
            <div><p>单位成本</p><b>{{after.cost?fmt(after.cost/10000,4):'—'}}</b></div>
            <div v-if="after.realized!=null"><p>本次盈亏约</p><b>{{signedMoney(after.realized)}}</b></div>
          </template>
        </div>
        <div class="tip" :class="{warn:calculation?.error}">{{calculation?.error||'只记录已发生的变动，按发生顺序录入，不会实际转账或下单。已计入当前余额的交易请勿重复记录。'}}</div>
        <div class="end"><button type="button" class="plain" @click="modal=''">取消</button>
          <button class="primary" type="submit" :disabled="!after">确认记账</button></div>
      </form>
      <form class="stack" v-else-if="modal==='funds'" @submit.prevent="saveFunds">
        <div class="tabs funding-tabs">
          <button type="button" :class="{active:draft.mode==='auto'}" @click="draft.mode='auto'">按持仓估算</button>
          <button type="button" :class="{active:draft.mode==='manual'}" @click="draft.mode='manual'">手填券商快照</button>
        </div>
        <div class="row fields">
          <label>本金（元）<input name="principal" v-model.trim="draft.principal" inputmode="decimal" required placeholder="累计净投入"/></label>
          <label>可用资金（元）<input name="available" v-model.trim="draft.available" inputmode="decimal" required placeholder="当前可用现金"/></label>
        </div>
        <div class="row fields" v-if="draft.mode==='auto'">
          <label>冻结及其他资金（元）<input name="other" v-model.trim="draft.other" inputmode="decimal" required placeholder="未计入可用的金额"/></label>
          <label>持仓市值（元）<input :value="money(metrics.market)" readonly title="自动汇总全部持仓"/></label>
        </div>
        <div class="row fields" v-else>
          <label>总资产（元）<input name="assets" v-model.trim="draft.assets" inputmode="decimal" required placeholder="券商显示的总资产"/></label>
          <label>持仓市值（元）<input name="market" v-model.trim="draft.market" inputmode="decimal" required placeholder="券商显示的证券市值"/></label>
        </div>
        <p>{{draft.mode==='auto'?'总资产按持仓市值、可用和冻结及其他资金之和估算。':'按录入时的数据保存。总资产扣除市值和可用资金后，余额计入冻结及其他资金。'}}本金按累计净投入填写，非正时不显示收益率。其他金额须非负，最多两位小数。</p>
        <div v-if="invalidBalance" class="tip warn">总资产不能低于市值与可用资金之和，请核对券商快照。</div>
        <div v-else-if="draft.mode==='auto'&&metrics.missing" class="tip warn">缺少 {{metrics.missing}} 只报价，可先保存资金，报价补齐后计算仓位。</div>
        <div v-else-if="preview" class="fund-preview" aria-live="polite">
          <div><p>总资产</p><b>{{money(estimate.assets)}}</b></div>
          <div><p>仓位</p><b>{{ratio(estimate.weight)}}</b></div>
          <div><p>{{draft.mode==='manual'?'冻结及其他':'账户盈亏'}}</p><b>{{draft.mode==='manual'?money(estimate.other):signedMoney(estimate.profit)}}</b></div>
        </div>
        <div v-else class="tip">请填写完整金额，未持有的资金项可填 0。</div>
        <div class="end"><button class="plain" type="button" @click="modal=''">取消</button>
          <button type="submit" class="primary" :disabled="!preview||invalidBalance">保存仓位设置</button></div>
      </form>
      <template v-else-if="modal==='archive'">
        <p>从当前自选列表移出并停止该标的提醒？历史记录仍保留在本机。</p>
        <div class="end"><button class="secondary" @click="modal='watch'">取消</button><button class="primary" @click="send('archive',{code:edit.code});modal=''">移出自选</button></div>
      </template>
      <form v-else class="stack" @submit.prevent="generate">
        <label>简报类型<select v-model="slot"><option :value="st.manual.id">{{st.manual.name}}</option>
          <option v-for="s in scheduled" :key="s.id" :value="s.id">{{s.name}} · {{s.time}}</option></select></label>
        <div class="tip">按当前报价与操作计划参数生成，不占用定时次数。{{st.watch.length}} 只自选，{{positions.length}} 只持仓。</div>
        <div class="between">
          <div><h3 class="row"><Cloud :size="16"/>附加 AI 解读</h3><p>{{st.config.provider==='local'?'请先在偏好设置的 AI 服务中配置。':names[st.config.provider]+' · '+st.config.models[st.config.provider]+(st.config.provider==='ollama'?' · 本机端口':' · 可能产生 API 费用')}}</p></div>
          <input type="checkbox" role="switch" :disabled="st.config.provider==='local'" v-model="cloud" aria-label="附加 AI 解读"/>
        </div>
        <template v-if="cloud">
          <p>{{selectedSlot?.prompt}}</p>
          <label>追加研究问题（可选）<textarea v-model.trim="question" maxlength="500" rows="3" placeholder="例如，哪些信号需要下午再次核实？"></textarea></label>
          <p class="small">将发送指数、公开行业 ETF 对比、报告要求、问题{{st.config.trackBrief?'、公开追踪样本':''}}{{st.config.shareWatch?'、自选报价':''}}{{st.config.sharePositions?'、持仓盈亏与风险':''}}。请勿输入密钥或个人身份信息。</p>
        </template>
        <div class="end"><button type="button" class="plain" @click="modal=''">取消</button><button class="primary" type="submit" :disabled="pending"><Sparkles :size="16"/>{{pending?'生成中…':cloud?'调用 '+names[st.config.provider]:'生成本地简报'}}</button></div>
      </form>
    </section>
  </div>
 </div>
 <div v-else class="empty tall"><ChartCandlestick :size="36"/><h2>StockTrade</h2><p>正在连接本地工作区…</p></div>
 <div v-if="notice.message" class="toast" :class="notice.kind" @click="notice.message=''">
   <Info v-if="notice.kind==='error'" :size="18"/><CheckCircle2 v-else :size="18"/>{{notice.message}}
 </div>
</template>
