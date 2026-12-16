<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { Save, KeyRound, CalendarDays, DatabaseBackup, CircleHelp, Check, Clock3, Plus, Trash2,
  Copy, ShieldCheck, MonitorCheck, Radio, LoaderCircle, CircleCheck, TriangleAlert, CircleX } from 'lucide-vue-next'
import { config as cfg,state as st,chart,send,working,toast,mcpCheck,type ScheduleSlot,type LineResult } from './core'
import PriceChart from './PriceChart.vue'
const props=defineProps<{initial:string}>()
const tab=ref(props.initial==='ai'?'AI 服务':props.initial==='chart'?'图表与配色':props.initial==='data'?'行情与数据':'定时简报')
const vendor=computed(()=>cfg.value?.provider||'local')
const profile=computed(()=>cfg.value?.profiles[vendor.value])
function choose(id:string){
  if(!cfg.value||id===vendor.value)return
  // 供应商切换后需要重新选择定时与共享范围，避免旧授权随配置转移。
  cfg.value.provider=id
  cfg.value.trackBrief=cfg.value.cloudSchedule=cfg.value.shareWatch=cfg.value.sharePositions=false
}
const tabs=['定时简报','操作计划','图表与配色','AI 服务','行情与数据','MCP 接入']
const format=ref<'toml'|'json'>('toml')
const checkIcons={ok:CircleCheck,warn:TriangleAlert,error:CircleX}
const checkLabels={ok:'通过',warn:'注意',error:'失败'}
const coverage=computed(()=>st.value?.calendarEnd==='未确认'?'本年度交易日历未确认':'交易日历覆盖至 '+st.value?.calendarEnd)
const appearance=computed(()=>cfg.value!.chartStyle)
const palette=computed(()=>appearance.value.colors)
const swatches={rise:'上涨',fall:'下跌',close:'收盘线',ma5:'MA5',ma10:'MA10',ma20:'MA20',strategy:'策略收益',benchmark:'持有基准'}
const current=computed(()=>chart.value?.code||'000001.SH')
const preview=ref<LineResult[]>([])
const examples=computed(()=>[
  ['水平线',String(chart.value?.rows.at(-1)?.[2]??'')],
  ['上轨','MA(CLOSE,20)*1.05'],['下轨','MA(CLOSE,20)*0.95'],
  ['前高','REF(HHV(HIGH,20),1)'],['前低','REF(LLV(LOW,20),1)'],['EMA12','EMA(CLOSE,12)']
])
function setDirection(reverse:boolean){
  const {rise,fall}=st.value!.chartDefaults
  palette.value.rise=reverse?fall:rise
  palette.value.fall=reverse?rise:fall
}
function resetColors(){
  appearance.value.colors={...st.value!.chartDefaults}
  appearance.value.follow=true
}
function addLine(label='自定义线',expression='MA(CLOSE,60)'){
  const lines=appearance.value.lines
  if(lines.length>=6)return
  let name=label
  for(let i=2;lines.some(d=>d.name===name);i++)name=label+i
  // 水平价位默认只在当前标的上绘制，避免切换证券后破坏纵轴比例。
  const colors=['#087eaa','#d06c28','#774fc0','#a03d73','#278948','#435d78']
  const color=colors.find(c=>!lines.some(l=>l.color===c))||colors[lines.length]
  lines.push({name,expression,color,code:current.value,enabled:true})
  nextTick(()=>document.querySelector<HTMLInputElement>('.formula-row:last-child .expression')?.focus())
}
const detail=ref(''),removing=ref('')
const active=computed(()=>cfg.value?.slots.find(s=>s.id===detail.value)||cfg.value?.slots[0])
const nameInput=ref<HTMLInputElement>()
const list=ref<HTMLElement>()
const enabled=computed(()=>cfg.value?.slots.filter(s=>s.enabled)||[])
const conflict=computed(()=>{
  const seen=new Set<string>()
  for(const s of enabled.value){
    if(s.time&&seen.has(s.time))return s.time
    seen.add(s.time)
  }
  return ''
})
const dirty=computed(()=>JSON.stringify(cfg.value)!==JSON.stringify(st.value?.config))
function selectSlot(s:ScheduleSlot){
  if(s.id!==active.value?.id)removing.value=''
  detail.value=s.id
}
function addSlot(){
  if(!cfg.value||!st.value)return
  const rows=cfg.value.slots,used=new Set(rows.map(s=>s.time))
  const [h,m]=(active.value?.time||'09:00').split(':').map(Number)
  let time=''
  for(let i=0;i<1440;i++){
    const minutes=(h*60+m+30+i)%1440
    const candidate=[Math.floor(minutes/60),minutes%60].map(n=>String(n).padStart(2,'0')).join(':')
    if(!used.has(candidate)){time=candidate;break}
  }
  if(!time)return toast('当天所有分钟均已有时段，请修改现有时段','error')
  const names=new Set(rows.map(s=>s.name))
  let name='自定义简报'
  for(let n=2;names.has(name);n++)name='自定义简报 '+n
  // 同类时段使用独立标识，改名或调整时间不改变当天的执行记录。
  const row={...st.value.manual,id:'slot-'+crypto.randomUUID(),name,time,enabled:true}
  rows.push(row)
  selectSlot(row)
  nextTick(()=>{
    list.value?.lastElementChild?.scrollIntoView({block:'nearest'})
    nameInput.value?.focus()
    nameInput.value?.select()
  })
}
function changeKind(kind:string){
  const s=active.value,data=st.value
  if(!s||!data)return
  const choices=[data.manual,...data.templates]
  const base=choices.find(t=>t.kind===kind),old=choices.find(t=>t.kind===s.kind)
  if(!base)return
  // 切换类型时仅替换预设内容，保留用户手填的名称和提示词。
  if(s.name===old?.name||s.name==='自定义简报')s.name=kind==='custom'?'自定义简报':base.name
  if(s.prompt===old?.prompt)s.prompt=base.prompt
  if(s.limit===old?.limit)s.limit=base.limit
  s.kind=kind
}
function removeSlot(){
  const rows=cfg.value?.slots
  if(!rows||!removing.value||removing.value!==active.value?.id)return
  const i=rows.findIndex(s=>s.id===removing.value)
  if(i<0)return
  rows.splice(i,1)
  detail.value=rows[Math.min(i,rows.length-1)]?.id||''
  removing.value=''
}
function restoreSlots(){
  if(!cfg.value||!st.value||cfg.value.slots.length)return
  cfg.value.slots=structuredClone(st.value.templates)
  detail.value=cfg.value.slots[0].id
}
function save(){
  if(!cfg.value)return
  if(palette.value.rise===palette.value.fall){
    tab.value='图表与配色'
    return toast('请为上涨和下跌选择不同的颜色','error')
  }
  const bad=cfg.value.slots.find(s=>!s.time||!s.name.trim()||!s.prompt.trim()||
    !Number.isInteger(s.limit)||s.limit<80||s.limit>600)
  if(bad){
    selectSlot(bad)
    tab.value='定时简报'
    return toast('请填写名称、时间、关注重点和 80 至 600 的整数字数','error')
  }
  if(conflict.value){
    tab.value='定时简报'
    return toast('请先处理重复的启用时间','error')
  }
  if(cfg.value.provider==='local')cfg.value.cloudSchedule=false
  removing.value=''
  send('config',cfg.value)
}
function reset(){
  if(st.value)cfg.value=structuredClone(st.value.config)
  removing.value=''
}
</script>
<template>
 <template v-if="st && cfg">
  <div class="between wrap">
    <div class="tabs"><button v-for="t in tabs" :key="t" :class="{active:t===tab}" :aria-pressed="t===tab" @click="tab=t">{{t}}</button></div>
    <div class="row" v-if="tab!=='MCP 接入'">
      <button class="plain" v-if="dirty" @click="reset">放弃改动</button>
      <button class="primary" @click="save"><Save :size="15"/>{{dirty?'保存设置':'保存'}}</button>
    </div>
    <span v-else-if="dirty" class="small muted">其他选项卡的改动尚未保存</span>
  </div>
  <template v-if="tab==='定时简报'">
    <section class="panel">
      <div class="between fieldrow">
        <div><h2>本机交易日简报</h2><p>需要应用运行且电脑唤醒 · 北京时间 · 每个时段每个交易日最多一份</p></div>
        <input type="checkbox" role="switch" v-model="cfg.schedule" aria-label="总开关"/>
      </div>
      <div class="between schedule-heading">
        <div class="row wrap"><h3>定时时段</h3><span class="badge">已选 {{enabled.length}} / {{cfg.slots.length}}</span>
          <span class="small muted">{{cfg.schedule?'保存后按时间排序':'总开关已关，仅手动生成'}}</span></div>
        <button class="soft" @click="addSlot"><Plus :size="16"/>新增时段</button>
      </div>
      <div v-if="conflict" class="tip warn" role="alert">{{conflict}} 有多个启用的简报，请调整时间或停用其中一条。</div>
      <div class="split-settings" v-if="active">
        <div class="schedule-list" ref="list">
          <div v-for="s in cfg.slots" :key="s.id" class="row schedule"
            :class="{chosen:active.id===s.id,conflict:conflict&&s.time===conflict&&s.enabled}" @click="selectSlot(s)">
            <input type="checkbox" role="switch" v-model="s.enabled" :aria-label="s.name"/>
            <button class="text" :title="s.name" @click="selectSlot(s)">{{s.name||'未命名时段'}}</button>
            <input type="time" v-model="s.time" :aria-label="s.name+'时间'" @focus="selectSlot(s)"/>
          </div>
        </div>
        <div class="stack slot-editor">
          <div class="between">
            <h3 class="row"><Clock3 :size="16"/>{{active.time||'待设置'}} · 时段详情</h3>
            <button class="text remove-slot" @click="removing=active.id"><Trash2 :size="15"/>删除时段</button>
          </div>
          <div v-if="removing===active.id" class="tip warn between wrap" role="alert">
            <span>移除「{{active.name}}」？已生成的报告会保留。</span>
            <div class="row"><button class="text" @click="removing=''">取消</button>
            <button class="text remove-slot" @click="removeSlot">确认删除</button></div>
          </div>
          <div class="row fields">
            <label>简报名称<input ref="nameInput" name="slot-name" maxlength="32" v-model="active.name"/></label>
            <label>分析类型<select name="slot-kind" :value="active.kind" @change="changeKind(($event.target as HTMLSelectElement).value)">
              <option value="custom">综合观察</option>
              <option v-for="t in st.templates" :key="t.kind" :value="t.kind">{{t.name}}</option>
            </select></label>
          </div>
          <label>AI 关注重点<textarea rows="3" maxlength="500" v-model="active.prompt"></textarea></label>
          <label>建议字数（80 – 600 字）<input type="number" min="80" max="600" step="1" v-model.number="active.limit"/></label>
          <p class="muted">名称仅在本机显示。关注重点仅在启用 AI 解读时发送，请勿填写密钥。已生成的时段当天改时后不会重复执行。</p>
        </div>
      </div>
      <div class="empty" v-else>
        <Clock3 :size="27"/><h3>暂无定时时段</h3><p>可新增任意时段，或继续手动生成即时简报。</p>
        <button class="secondary" @click="restoreSlots">恢复五个预设时段</button>
      </div>
      <div class="between fieldrow">
        <div><h3>开盘后首次补充分析</h3><p>需启用早盘观察类型。09:30–11:30 首次运行时本地复核一次，已有早盘报告或临近定时简报时跳过。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.startCheck" aria-label="首次补充分析"/>
      </div>
      <div class="between fieldrow">
        <div><h3>盘后日线补充复盘</h3><p>需启用盘后复盘类型。15:01–22:00 每 15 分钟重试缺失的当日日线，已生成的盘后报告缺日线时本机补一份，不追加 AI 费用。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.closeCheck" aria-label="日线补充复盘"/>
      </div>
      <div class="between fieldrow">
        <div><h3>错过后补报</h3><p>启动或唤醒后仅补当天有效窗口内的任务，按实际数据时间生成。</p></div>
        <select v-model.number="cfg.grace"><option v-for="m in [0,5,10,15,30]" :value="m" :key="m">{{m?m+' 分钟内':'仅当分钟'}}</option></select>
      </div>
      <div class="between fieldrow">
        <div><h3>定时报告自动调用 AI</h3><p>{{vendor==='local'?'在「AI 服务」选择并配置模型后可用。':'可能按次计费。调用失败时保留本地摘要，不自动重试。'}}</p></div>
        <input type="checkbox" role="switch" aria-label="定时调用 AI" :disabled="vendor==='local'" v-model="cfg.cloudSchedule"/>
      </div>
    </section>
    <div class="tip"><CalendarDays :size="17"/>{{coverage}}。周末与休市日跳过，未确认日期暂停。{{st.tray?'监控或定时开启后，关窗会收至托盘。':'当前无托盘，关窗会退出。'}}</div>
  </template>
  <template v-if="tab==='操作计划'">
    <section class="panel stack">
      <div class="row"><h2>仓位与风险预算</h2><span class="badge">仅本机测算</span></div>
      <div class="between fieldrow"><div><h3>5 分钟盯盘</h3><p>与交易时段自动刷新共用开关。仅复核最新计划，分钟数据中断或报价延迟时暂停。持仓风险线按快照检查。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.auto" aria-label="5 分钟盯盘"/></div>
      <div class="between fieldrow"><h3>同一标的同类计划提醒间隔</h3>
        <select v-model.number="cfg.cooldown"><option v-for="m in [5,15,30,60]" :key="m" :value="m">{{m}} 分钟</option></select></div>
      <p>以下默认值为测算示例，请按个人承受能力和券商费率调整。保存后用于新的定时与手动简报，历史报告不重算。</p>
      <div class="row fields">
        <label>单笔风险占总资产（%）<input name="risk" type="number" v-model.number="cfg.plan.risk" min="0.01" max="100" step="0.01"/></label>
        <label>单只仓位上限（%）<input name="single" type="number" v-model.number="cfg.plan.single" min="0.01" max="100" step="0.01"/></label>
        <label>总仓位上限（%）<input name="total" type="number" v-model.number="cfg.plan.total" min="0.01" max="100" step="0.01"/></label>
      </div>
      <div class="row fields">
        <label>止损幅度（%）<input name="stop" type="number" v-model.number="cfg.plan.stop" min="0.01" max="99" step="0.01"/></label>
        <label>止盈幅度（%）<input name="gain" type="number" v-model.number="cfg.plan.gain" min="0.01" max="1000" step="0.01"/></label>
      </div>
      <p>已有持仓按成本计算，个股设置的亏损线优先。新仓按入场区间上沿测算，单笔风险包括买入与止损卖出的估算费用。跳空或无法卖出可能导致实际损失更高。</p>
      <h3>手续费估算</h3>
      <div class="row fields">
        <label>每边佣金（万分之）<input name="commission" type="number" v-model.number="cfg.plan.commission" min="0" max="30" step="0.01"/></label>
        <label>每边最低佣金（元）<input name="minimum" type="number" v-model.number="cfg.plan.minimum" min="0" max="1000" step="0.01"/></label>
      </div>
      <p>沪深主板股票另估双向过户费和卖出印花税，ETF 只估佣金。补仓和减仓记账时请填写实际总费用。</p>
    </section>
    <div class="tip"><CircleHelp :size="17"/>本地计划用六只行业 ETF、主板样本和有效的日线池筛选。缺少报价或资金时会提示观望。资金、风险参数与记账明细不随简报发送。</div>
  </template>
  <template v-if="tab==='图表与配色'">
    <div class="appearance lift">
      <section class="panel palette">
        <div class="between"><h2>图表配色</h2><button class="text" @click="resetColors">恢复默认配色</button></div>
        <div class="segment">
          <button v-for="(label,i) in ['红涨绿跌','绿涨红跌']" :key="label"
            :class="{active:palette.rise===(i?st.chartDefaults.fall:st.chartDefaults.rise)&&palette.fall===(i?st.chartDefaults.rise:st.chartDefaults.fall)}"
            @click="setDirection(i===1)">{{label}}</button>
        </div>
        <div class="swatches">
          <label v-for="(label,k) in swatches" :key="k" :title="palette[k]">
            <input type="color" v-model="palette[k]" :aria-label="label+'颜色'" @input="k==='close'&&(appearance.follow=false)"/>
            {{label}}
          </label>
        </div>
        <label class="row"><input type="checkbox" v-model="appearance.follow"/>收盘线跟随区间涨跌</label>
        <p class="small">涨跌色同步应用到 K 线、成交量、行情和盈亏。选择收盘线颜色可改用固定色。</p>
      </section>
      <PriceChart :preview="appearance" @evaluated="preview=$event"/>
    </div>
    <section class="panel stack tight lift">
      <div class="between wrap">
        <div class="row"><h2>公式线</h2><span class="badge">{{appearance.lines.length}} / 6</span></div>
        <button class="soft" :disabled="appearance.lines.length>=6" @click="addLine()"><Plus :size="15"/>新增公式线</button>
      </div>
      <div class="row wrap presets">
        <span class="muted small">从示例添加</span>
        <button v-for="[label,expr] in examples" :key="label" class="plain" :disabled="appearance.lines.length>=6"
          :title="expr||'请输入水平价位'" @click="addLine(label,expr)">{{label}}</button>
      </div>
      <div v-if="appearance.lines.length" class="formula-list">
        <div v-for="(d,i) in appearance.lines" :key="i" class="formula-row">
          <input type="checkbox" role="switch" v-model="d.enabled" :aria-label="'启用第 '+(i+1)+' 条线'"/>
          <input type="color" v-model="d.color" :aria-label="'第 '+(i+1)+' 条线颜色'"/>
          <input v-model="d.name" aria-label="公式名称" maxlength="16" placeholder="名称"/>
          <input v-model="d.expression" class="expression" aria-label="公式" maxlength="120" spellcheck="false"
            :aria-invalid="!!preview[i]?.error" placeholder="如 MA(C,20)*1.05"/>
          <select v-model="d.code" aria-label="生效范围">
            <option :value="current">{{current}}</option>
            <option v-if="d.code&&d.code!==current" :value="d.code">{{d.code}}</option>
            <option value="">所有证券</option>
          </select>
          <button class="icon" title="移除公式线" :aria-label="'移除'+d.name" @click="appearance.lines.splice(i,1)"><Trash2 :size="16"/></button>
          <small v-if="preview[i]?.error" class="warn" role="alert">{{preview[i].error}}</small>
          <small v-else-if="d.enabled&&d.code&&d.code!==current" class="muted">仅在 {{d.code}} 上显示</small>
          <small v-else-if="d.enabled&&preview[i]&&preview[i].values.at(-1)==null" class="muted">末日无有效值，请检查样本长度和除数。</small>
        </div>
      </div>
      <p>输入数值画水平线，或用开、高、低、收（O、H、L、C）和四则运算组合。支持 MA 均线、EMA 指数均线、HHV 最高、LLV 最低、REF 向前引用，周期 1–180 根。用 REF(HHV(H,20),1) 可取此前 20 根的最高价，不含当天。</p>
      <p>虚线按图中已有日线计算，盘中末根可能变化。仅保存在本机，不发送给模型，也不参与提醒或回测。预览满意后请点击「保存设置」。</p>
    </section>
  </template>
  <template v-if="tab==='AI 服务'">
    <section class="panel stack">
      <div class="between"><h2>模型服务</h2><span class="badge">切换服务会关闭定时 AI 与信息共享</span></div>
      <div class="providers">
        <button v-for="(name,p) in st.providers" :key="p" :class="{chosen:vendor===p}" @click="choose(String(p))">
          <div class="between"><h3>{{name}}</h3><Check v-if="vendor===p" :size="17"/></div>
          <p>{{p==='local'?'无需密钥 · 规则生成':p==='ollama'?'本机端口 · 无需密钥':st.keyStatus[p]+' · 按用量计费'}}</p>
        </button>
      </div>
      <template v-if="profile">
        <div class="between"><h3>{{st.providers[vendor]}} · 模型配置</h3>
          <button v-if="vendor!=='ollama'" class="secondary" @click="send('key',{vendor})"><KeyRound :size="16"/>配置 API Key</button>
        </div>
        <div class="row fields">
          <label>默认模型<input name="model" v-model.trim="cfg.models[vendor]" maxlength="128"/></label>
          <label>定时简报<input name="scheduled-model" v-model.trim="profile.schedule" placeholder="沿用默认模型" maxlength="128"/></label>
          <label>选股与诊断<input name="research-model" v-model.trim="profile.research" placeholder="沿用默认模型" maxlength="128"/></label>
        </div>
        <div class="row fields">
          <label>输出上限（Token）<input v-model.number="profile.limit" type="number" min="256" max="32768"/></label>
          <label>超时（秒）<input v-model.number="profile.timeout" type="number" min="10" max="300"/></label>
          <label v-if="vendor!=='openai'">采样温度（0–1）<input v-model.number="profile.temperature" type="number" min="0" max="1" step="0.1" placeholder="模型默认"/></label>
        </div>
        <label v-if="vendor==='qwen'">百炼业务空间 ID（北京）<input v-model.trim="profile.workspace" maxlength="63" placeholder="留空使用原北京地域公共域名"/></label>
        <p v-if="vendor==='ollama'">先启动本机 Ollama，填写已安装的模型名称。仅连接 127.0.0.1:11434，不发送密钥。是否转发数据取决于本机服务及所选模型。</p>
        <p v-else>密钥在独立窗口录入，可选存入系统密钥库。首次读取成功后，本次运行会在内存中复用。完全退出后清空，重启时系统可能再次询问。模型参数与费用以服务商为准。</p>
        <div class="tip"><CircleHelp :size="17"/>简报默认只发送指数、行业样本、要求和问题。研究页按需发送所选标的公开数据、公告标题与问题。下方共享开关只用于简报。</div>
        <div class="between fieldrow"><div><h3>追踪简报方向</h3><p>AI 简报附带最多 3 只公开日线候选或行业 ETF，记录未来 5 个交易日的判断。沿用同次调用，可能增加用量。格式不合格时不计入。</p></div>
          <input type="checkbox" role="switch" v-model="cfg.trackBrief" aria-label="追踪简报方向"/></div>
        <div class="between fieldrow"><div><h3>附带自选行情</h3><p>发送最多 15 只关注标的的名称、价格、涨跌和时间，持仓标的优先。</p></div>
          <input type="checkbox" role="switch" v-model="cfg.shareWatch" aria-label="共享自选行情"/></div>
        <div class="between fieldrow"><div><h3>附带持仓盈亏与风险</h3><p>会发送标的名称、估算盈亏金额及比例、触发风险，可能推算持仓。默认关闭。</p></div>
          <input type="checkbox" role="switch" v-model="cfg.sharePositions" aria-label="共享持仓风险"/></div>
      </template>
      <div v-else class="tip"><Check :size="17"/>行情、持仓分析、提醒与本地简报可独立运行。选择云端模型后，手动解读和定时解读仍需分别开启。</div>
    </section>
  </template>
  <template v-else-if="tab==='行情与数据'">
    <section class="panel">
      <div class="between fieldrow"><div><h2>交易时段自动刷新</h2><p>批量更新指数、自选及当前标的。关闭时可手动刷新，定时简报单独获取行情。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.auto" aria-label="自动刷新"/></div>
      <div class="between fieldrow"><div><h3>刷新间隔</h3><p>仅连续竞价且收到有效新报价时检查穿越，停牌或延迟时暂停。</p></div>
        <select v-model.number="cfg.interval"><option v-for="s in [5,10,15,30,60]" :key="s" :value="s">{{s}} 秒</option></select></div>
      <div class="between fieldrow"><div><h3>系统桌面通知</h3><p>需要允许系统通知。条件提醒始终留在应用内。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.notify" aria-label="系统通知"/></div>
      <div class="between fieldrow"><div><h3>更新交易日历</h3><p>{{coverage}}<span v-if="st.calendarNext"> · {{st.calendarNext}}</span></p>
        <p>从 BaoStock 核对全年数据。跨年回测缺少上年日历时，可手动补查。</p></div>
        <button class="secondary" :disabled="working('bao')" @click="send('sync',{kind:'calendar'})"><CalendarDays :size="16"/>{{working('bao')?'正在同步':'更新日历'}}</button></div>
      <div class="between fieldrow"><div><h3>日历自动补齐</h3><p>过去 31 天到未来 45 天内有缺口时，每天自动检查一次。{{st.calendarNeed?'未确认的日期暂停自动任务。':'近期日历完整。'}}</p></div>
        <input type="checkbox" role="switch" v-model="cfg.autoCalendar" aria-label="日历自动补齐"/></div>
      <div class="between fieldrow"><div><h3>每日自动备份</h3><p>本机每天运行时备份一次。升级时先备份旧账户，不自动清理。{{st.lastBackup?'最近手动或每日备份 '+st.lastBackup.slice(0,19).replace('T',' '):''}}</p></div>
        <input type="checkbox" role="switch" v-model="cfg.dailyBackup" aria-label="每日自动备份"/></div>
      <div class="between fieldrow"><div><h3>个人数据库备份</h3><p>{{st.location}}<br>备份文件位于 backups 子目录，包含自选、持仓和报告。请保护好这些本地文件。</p></div>
        <button class="secondary" @click="send('backup')"><DatabaseBackup :size="16"/>立即备份</button></div>
    </section>
    <div class="tip">优先使用腾讯行情。快照缺失、异常或延迟时向东方财富查询对应证券，日线缺失或不连续时尝试整组切换。连续竞价中超过 60 秒的报价标为延迟。BaoStock 提供盘后筛选数据。请求携带证券代码，仅供个人研究。</div>
  </template>
  <section v-else-if="tab==='MCP 接入'" class="panel mcp lift">
    <div class="between wrap">
      <div class="row"><h2>连接外部 AI</h2><span class="badge"><ShieldCheck :size="14"/>只读研究</span></div>
      <span class="muted small">{{st.mcp.packaged?'安装版':'源码版'}} · 本机 stdio</span>
    </div>
    <p>AI 客户端通过模型上下文协议（MCP）按需启动本机工具，查询行情、已收盘日线和公开候选评分，比较行业或运行模拟回测。</p>
    <div class="mcp-grid">
      <div class="stack mcp-config">
        <h3>客户端配置</h3>
        <div class="between wrap">
          <div class="segment" role="group" aria-label="配置格式">
            <button :class="{active:format==='toml'}" :aria-pressed="format==='toml'" @click="format='toml'">Codex TOML</button>
            <button :class="{active:format==='json'}" :aria-pressed="format==='json'" @click="format='json'">通用 JSON</button>
          </div>
          <button class="primary" :disabled="!st.mcp.available" @click="send('copyMcp',{format})"><Copy :size="15"/>复制配置</button>
        </div>
        <template v-if="st.mcp.available">
          <pre tabindex="0" aria-label="配置预览">{{st.mcp[format]}}</pre>
          <p v-if="format==='toml'">将此段合并到 Codex 的 <code>~/.codex/config.toml</code>。已有同名配置时只更新该段，然后新建会话。</p>
          <p v-else>在客户端的 MCP 配置中合并 <code>stocktrade</code> 条目，保留其他服务，保存后重新连接。</p>
        </template>
        <div v-else class="tip warn" role="alert">
          <TriangleAlert :size="16"/>找不到 MCP 入口。{{st.mcp.packaged?'请重新安装完整应用或解压完整便携包。':'请检查源码目录和独立的 .venv-mcp 环境。'}}
        </div>
        <p>配置包含本机路径，分享前请隐藏用户名。移动{{st.mcp.packaged?'应用':'项目'}}后请更新客户端中的路径。</p>
        <p><strong>停用</strong>　在客户端断开并移除 <code>stocktrade</code>，保存后新建会话。</p>
      </div>
      <div class="stack mcp-tests">
        <h3>接入检测</h3>
        <div class="row wrap">
          <button class="soft" :disabled="working('mcp')" @click="send('checkMcp',{online:false})"><MonitorCheck :size="16"/>本机自检</button>
          <button class="secondary" :disabled="!st.mcp.available||working('mcp')" @click="send('checkMcp',{online:true})"><Radio :size="16"/>行情源检测</button>
        </div>
        <div>
          <p>本机自检无需联网，检查启动、协议握手、工具列表和无效参数拦截。</p>
          <p>行情源检测会联网查询 <code>600036.SH</code> 的报价和日线，可能需要数十秒。</p>
        </div>
        <div role="status" aria-live="polite" class="mcp-report">
          <div v-if="working('mcp')" class="row"><LoaderCircle :size="16" class="spin"/>正在检测，可离开本页稍后查看</div>
          <template v-else-if="mcpCheck">
            <div class="between wrap small muted">
              <strong>{{mcpCheck.online?'行情源检测':'本机自检'}}</strong>
              <time>{{mcpCheck.checkedAt.replace('T',' ').slice(0,19)}}</time>
            </div>
            <div class="mcp-result" v-for="(item,i) in mcpCheck.checks" :key="i">
              <div class="row gap" :class="'status-'+item.status">
                <component :is="checkIcons[item.status]" :size="15"/>{{item.label}} · {{checkLabels[item.status]}}
              </div>
              <p>{{item.detail}}</p>
            </div>
          </template>
          <p v-else>建议先运行本机自检。接入后，在 AI 客户端确认能看到 5 个工具。首次查公开评分或行业时可能需要几分钟，请在同一会话中重试。</p>
        </div>
      </div>
    </div>
    <div class="tip"><ShieldCheck :size="17"/>工具不读取个人账户、持仓或密钥，也不能下单。行情源会收到查询代码，AI 客户端可能把参数和结果发给模型，请只使用模拟本金。</div>
  </section>
 </template>
</template>
<style scoped>
.mcp>p{margin-top:6px}
.mcp-grid{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:22px;border-top:1px solid var(--border);margin:16px 0;padding-top:16px}
.mcp-grid .stack{gap:11px;min-width:0}
.mcp-grid p,.mcp-report{font-size:12.5px}
.mcp-tests{padding-left:22px;border-left:1px solid var(--border)}
.mcp-config pre,.mcp-report{margin:0;border-radius:10px;padding:12px 14px;background:var(--hover);overflow-wrap:anywhere}
.mcp-config pre{font:12px/1.6 ui-monospace,Consolas,monospace;white-space:pre-wrap;overflow:auto;max-height:195px;color:#284956}
.mcp code,.mcp strong{color:var(--ink)}
.mcp-result{margin-top:9px;line-height:1.6}
.mcp-result .row{font-weight:600}
.mcp-result p{padding-left:21px;line-height:1.55}
.status-ok{color:var(--teal)}.status-warn{color:#955722}.status-error{color:#ac3941}
@media(max-width:1220px){
  .tabs button{padding-inline:13px}
  .mcp-grid{gap:16px}.mcp-tests{padding-left:16px}
}
.appearance{display:grid;grid-template-columns:minmax(315px,34%) minmax(0,1fr);gap:16px}
.palette{display:flex;flex-direction:column;gap:16px}
.palette .segment button{flex:1;height:31px;font-size:13px}
.swatches{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px 6px}
.swatches label{display:flex;flex-direction:row;gap:6px;align-items:center;cursor:pointer;white-space:nowrap}
.appearance input[type=color],.formula-row input[type=color]{width:30px;height:30px;flex:none;cursor:pointer;border-radius:9px;padding:3px}
input[type=color]::-webkit-color-swatch-wrapper{padding:0}
input[type=color]::-webkit-color-swatch{border:0;border-radius:5px}
.appearance :deep(.chart){min-height:208px}
.appearance :deep(.legends){gap:6px 14px}
.presets .plain{padding:5px 11px;border:1px solid var(--border);border-radius:18px;font-size:12px}
.presets .plain:hover{background:var(--mint);color:var(--teal)}
.formula-row{display:grid;align-items:center;grid-template-columns:38px 30px minmax(100px,1fr) minmax(200px,3fr) 130px 32px;gap:6px 12px;border-top:1px solid var(--border);padding:12px 0}
.formula-row .expression{font-family:ui-monospace,Consolas,monospace}
.formula-row [aria-invalid=true]{border-color:#ca5944}
.formula-row small{grid-column:4/-1}
@media(max-width:1220px){.appearance{grid-template-columns:326px minmax(0,1fr);gap:12px}.swatches label{font-size:12px}}
</style>
