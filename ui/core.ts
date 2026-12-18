import { ref, shallowRef, computed, onMounted, onUnmounted, watch, type ComputedRef } from 'vue'
import { receiveLab } from './lab'

export type Quote = {
  code:string, name:string, price:number, prev:number, pct:number|null, open:number|null,
  high:number|null, low:number|null, amount:number|null, turnover:number|null,
  time:string, received:string, quality:string, source:string, traded:boolean, cached?:boolean, industry?:string, standard?:string
}
export const quoteStatus=(q?:Quote)=>q?(q.cached?'缓存 · ':'')+q.quality:'缺失'
export type Watched = {
  code:string, name:string, shares:number, cost:number, above:number|null, below:number|null,
  loss:number|null, groupname:string, sellable:number, manualFree:boolean
}
export type Funds = { principal:number, available:number, updated:string } & (
  {mode:'auto', other:number} | {mode:'manual', assets:number, market:number}
)
export type FundsDraft = {
  mode:Funds['mode'], principal:string, available:string, other:string, assets:string, market:string
}
export const operations={in:'资金转入',out:'资金转出',buy:'补仓',sell:'减仓'}
export type Movement={
  kind:keyof typeof operations, day:string, time:string, cash:number, available:number,
  principal:number, assets:number|null, code?:string, name?:string, quantity?:number,
  price?:number, fees?:number, before?:number, shares?:number, cost?:number, realized?:number
}
export const movementPreview=ref<{seq:number,item?:Movement,error?:string}>()
type Valuation={
  time:string,source:string,assets:number,principal:number,flow:number,profit:number,
  rate:number|null,drawdown:number|null
}
type PerformanceReview={
  segments:{reason:string,points:Valuation[]}[],entries:Movement[],hint:string,canMark:boolean
}
export type ChartData = {
  code:string, mode:string, time:string, source?:string, cached?:boolean, issue?:string,
  rows: [string,number,number,number,number,number][]
}
export type IntradayData = {
  code:string, day:string, time:string, source:string, prev:number|null, asOf?:string|null,
  cached?:boolean, issue?:string, rows:[string,number,number|null,number|null][]
}
export type FormulaLine = {name:string,expression:string,color:string,enabled:boolean,code:string}
export type LineResult = {values:(number|null)[],error?:string}
export type ChartStyle = {
  follow:boolean, lines:FormulaLine[],
  colors:Record<'rise'|'fall'|'ma5'|'ma10'|'ma20'|'close'|'strategy'|'benchmark',string>
}
type PlanItem = {
  code:string,name:string,unit:string,price:number,qty:number,side:'buy'|'hold',low?:number,high?:number,
  stop:number,gain:number,trim?:number,reason:string,budget?:number,risk?:number
}
type Study = {
  id:number,created:string,title:string,day:string,start:string,end:string,decision:string,
  poolDay:string,settings:Setting['plan'],items:PlanItem[]
}
type LiveStudy = Omit<Study,'items'> & {
  items:(PlanItem & {status:string,ignored:boolean,signal:boolean,available?:number,exitLimit?:number})[]
}
export type Report = {
  id:number, task_key:string|null, title:string, created:string, local_text:string, context:string,
  analysis:string, source:string, status:string, note:string, study:Study|null
}
export type ScheduleSlot = {
  id:string, kind:string, name:string, time:string, enabled:boolean, prompt:string, limit:number
}
export type Setting = {
  chartStyle:ChartStyle,
  auto:boolean, interval:number, notify:boolean, schedule:boolean, grace:number,
  startCheck:boolean, closeCheck:boolean, autoCalendar:boolean, dailyBackup:boolean, cooldown:number,
  plan:{risk:number,single:number,total:number,stop:number,gain:number,commission:number,minimum:number},
  provider:string, models:Record<string,string>,
  profiles:Record<string,{research:string,schedule:string,limit:number,timeout:number,temperature:number|null,workspace:string}>,
  shareWatch:boolean, sharePositions:boolean, cloudSchedule:boolean, trackBrief:boolean,
  slots:ScheduleSlot[]
}
export type State = {
  chartDefaults:ChartStyle['colors'],
  mcp:{packaged:boolean,available:boolean,toml:string,json:string},
  version:string, study:LiveStudy|null, calendarNeed:boolean, lastBackup:string,
  poolDay:string, poolTarget:string|null, syncNote:string,
  at:string, phase:string, config:Setting, templates:ScheduleSlot[], manual:ScheduleSlot,
  indices:string[], quotes:Record<string,Quote>,
  watch:Watched[], groups:string[], funds:Funds|null, movements:Movement[],
  busy:string[], reports:Report[], warning:string, tray:boolean, calendarEnd:string, calendarNext:string,
  alerts:{id:number,code:string,time:string,text:string,seen:number}[],
  providers:Record<string,string>,keyStatus:Record<string,string>, location:string
}
export type Pool = {
  kind:'screen'|'liquid', day:string, rows:Quote[], source:string, fetched:string,
  requested?:number,reference?:string,industryDay?:string,
  industries:{standard:string,name:string,pct:number,count:number,up:number}[]
}
type Bridge = {
  evaluateLines:(raw:string,done:(value:string)=>void)=>void,
  command:(name:string,data:string)=>void,
  state:{connect:(f:(raw:string)=>void)=>void},
  result:{connect:(f:(name:string,raw:string)=>void)=>void},
  notice:{connect:(f:(message:string,kind:string)=>void)=>void}
}
declare const qt:{webChannelTransport:unknown}
declare const QWebChannel: new(transport:unknown, cb:(channel:{objects:{desk:Bridge}})=>void)=>unknown

export const state = shallowRef<State>()
export const chart = shallowRef<ChartData>()
export const intraday = shallowRef<IntradayData>()
const refreshIntraday=ref(0)
export const pool = shallowRef<Pool>()
export const notice = ref({message:'', kind:''})
export const config = ref<Setting>()
// 离开设置页后仍能查看本次运行的检测结果，不把接入路径或诊断信息写进个人偏好。
export const mcpCheck = shallowRef<{
  online:boolean,checkedAt:string,checks:{label:string,status:'ok'|'warn'|'error',detail:string}[]
}>()
export const working = (name:string) => !!state.value?.busy.includes(name)
export const selected = computed(() => state.value?.quotes[chart.value?.code || '000001.SH'])
let bridge:Bridge
let timeout:number
export function toast(message:string,kind='info'){
  notice.value={message,kind}
  clearTimeout(timeout)
  timeout=window.setTimeout(()=>notice.value.message='',5200)
}
export function send(name:string,data:unknown={}){
  bridge?.command(name,JSON.stringify(data))
}
export function useIntraday(code:ComputedRef<string>,active:ComputedRef<boolean>){
  const data=computed(()=>{
    const d=intraday.value
    if(!active.value||d?.code!==code.value)return
    if(d.day&&state.value&&d.day<state.value.at.slice(0,10)&&!d.issue?.includes('历史分时')){
      return {...d,issue:['历史分时，非当日行情',d.issue].filter(Boolean).join(' · ')}
    }
    return d
  })
  const loading=computed(()=>active.value&&working('intraday.'+code.value))
  const minute=computed(()=>state.value?.at.slice(0,16))
  let requested=''
  function refresh(){
    if(!active.value||!code.value||loading.value)return
    requested=minute.value||''
    send('intraday',{code:code.value})
  }
  // 只跟随当前图表。行情快照可能每几秒刷新，分时在同一分钟内只自动请求一次。
  function auto(){
    const s=state.value
    if(!s?.config.auto||document.hidden||requested===minute.value)return
    const end=['11:31','15:01'].includes(s.at.slice(11,16))&&['午间休市','已收盘'].includes(s.phase)
    if(end||['连续竞价','收盘竞价'].includes(s.phase))refresh()
  }
  watch([code,active],()=>{
    if(!active.value)return
    intraday.value=undefined
    refresh()
  },{immediate:true})
  watch(refreshIntraday,refresh)
  watch([minute,()=>state.value?.config.auto],auto)
  function resume(){
    if(!document.hidden&&state.value?.config.auto&&requested!==minute.value)refresh()
  }
  onMounted(()=>document.addEventListener('visibilitychange',resume))
  onUnmounted(()=>document.removeEventListener('visibilitychange',resume))
  return {data,loading,refresh}
}
// 全部流水只在复盘页打开时接收，离开后丢弃迟到的回包。
let receivePerformance:((data:PerformanceReview)=>void)|undefined
export function usePerformance(){
  const data=shallowRef<PerformanceReview>()
  const load=()=>send('performance')
  onMounted(()=>{
    receivePerformance=result=>data.value=result
    load()
  })
  onUnmounted(()=>{receivePerformance=undefined})
  // 报价变化时只关心能否估值，不随每次刷新重读账本。
  watch([()=>state.value?.funds?.updated,()=>{
    const s=state.value
    if(s?.funds?.mode!=='auto')return ''
    return s.watch.filter(w=>w.shares).map(w=>w.code+quoteStatus(s.quotes[w.code])).join('|')
  }],load)
  return data
}
export function evaluateLines(expressions:string[],done:(results:LineResult[])=>void){
  bridge.evaluateLines(JSON.stringify(expressions),raw=>done(JSON.parse(raw)))
}
export function setupBridge(receive:(name:string)=>void) {
  if(typeof qt==='undefined' || typeof QWebChannel==='undefined'){
    toast('请从 StockTrade 桌面应用打开，当前页面未连接本机数据。','error')
    return
  }
  new QWebChannel(qt.webChannelTransport,channel=>{
    bridge=channel.objects.desk
    bridge.state.connect(raw=>{
      const data:State=JSON.parse(raw)
      state.value=data
      if(!config.value) config.value=structuredClone(data.config)
    })
    bridge.result.connect((name,raw)=>{
      receiveLab(name,raw)
      if(name==='chart')chart.value=JSON.parse(raw)
      if(name==='intraday')intraday.value=JSON.parse(raw)
      if(name==='refreshIntraday')refreshIntraday.value++
      if(name==='pool')pool.value=JSON.parse(raw)
      if(name==='movementPreview')movementPreview.value=JSON.parse(raw)
      if(name==='performance')receivePerformance?.(JSON.parse(raw))
      if(name==='performanceChanged'&&receivePerformance)send('performance')
      if(name==='mcpCheck')mcpCheck.value=JSON.parse(raw)
      if(name==='savedConfig')config.value=JSON.parse(raw)
      receive(name)
    })
    bridge.notice.connect(toast)
    send('init')
  })
}
export const fmt=(value?:number|null,digits=2)=>{
  if(value==null || !Number.isFinite(value))return '—'
  return value.toLocaleString('zh-CN',{minimumFractionDigits:digits,maximumFractionDigits:digits})
}
export const price=(v?:number|null)=>v==null?'—':fmt(v/10000,v%10?4:v%100?3:2)
export const delta=(q:Quote)=>!q.prev?'—':(q.price>q.prev?'+':'')+price(q.price-q.prev)
export const signed=(n?:number|null)=> n==null?'—': (n>0?'+':'')+fmt(n)
export const pct=(n?:number|null)=>n==null?'—':signed(n)+'%'
export const amount=(n?:number|null)=>n==null?'—':(n>=1e8?fmt(n/1e8)+' 亿':fmt(n/10000)+' 万')
export const tone=(n?:number|null)=>!n?'neutral':n>0?'up':'down'
export const money=(cents?:number|null)=>cents==null?'—':fmt(cents/100)
export const signedMoney=(cents?:number|null)=>cents==null?'—':signed(cents/100)
export const ratio=(n?:number|null)=>n==null?'—':fmt(n)+'%'

// 行情和单位成本用万分之一元，先按全部份额汇总，再四舍五入到分。
function toCents(n:bigint){
  return Number(n<0n?-((-n+50n)/100n):(n+50n)/100n)
}
export function holdings(rows:Watched[], quotes:Record<string,Quote>){
  let value=0n,cost=0n,missing=0,reference=0
  for(const w of rows){
    const q=quotes[w.code]
    if(!q||q.price<=0||!Number.isSafeInteger(q.price)||q.quality==='时间异常'){
      missing++
      continue
    }
    if(q.cached||!['有效','收盘','午收'].includes(q.quality)) reference++
    value+=BigInt(w.shares)*BigInt(q.price)
    cost+=BigInt(w.shares)*BigInt(w.cost)
  }
  // 有缺失时，避免把局部市值当成全账户估值。
  return {missing,reference, market:missing?null:toCents(value), pnl:missing?null:toCents(value-cost)}
}
export function overview(f:Funds|null, estimate:number|null){
  const market=f?.mode==='manual'?f.market:estimate
  const assets=f?.mode==='manual'?f.assets:
    f && market!=null ? market+f.available+f.other : null
  const other=f?.mode==='manual'?f.assets-f.market-f.available:f?.other
  const profit=f && assets!=null ? assets-f.principal:null
  return {market,assets,other,profit,weight:assets&&market!=null?market/assets*100:null,
    returns:f&&f.principal>0&&profit!=null?profit/f.principal*100:null}
}
export function editFunds(f:Funds|null,estimate:number|null):FundsDraft{
  const current=overview(f,estimate)
  const field=(v?:number|null)=>v==null?'':(v/100).toFixed(2)
  return {mode:f?.mode||'auto',principal:field(f?.principal),available:field(f?.available),
    other:field(current.other??0), assets:field(current.assets),market:field(current.market)}
}
export function previewFunds(raw:FundsDraft){
  const cents=(s:string)=>{
    if(!/^[0-9]{1,12}(?:\.[0-9]{1,2})?$/.test(s.trim()))return null
    const [whole,decimal='']=s.trim().split('.')
    return Number(whole)*100+Number(decimal.padEnd(2,'0'))
  }
  const absolute=cents(raw.principal.replace(/^-/,''))
  const principal=absolute==null?null:absolute*(raw.principal.startsWith('-')?-1:1),available=cents(raw.available)
  const other=cents(raw.other),assets=cents(raw.assets),market=cents(raw.market)
  if(principal==null||available==null)return null
  const common={principal,available,updated:''}
  if(raw.mode==='auto')return other==null?null:{...common,mode:'auto' as const,other}
  return assets==null||market==null?null:{...common,mode:'manual' as const,assets,market}
}
export const stamp=(v?:string)=>v?v.slice(5,19).replace('T',' '):'—'
export const dateText=(v:string)=>{
  const d=new Date(v.slice(0,10)+'T00:00:00Z')
  return v.slice(0,4)+' 年 '+Number(v.slice(5,7))+' 月 '+Number(v.slice(8,10))+' 日　星期'+'日一二三四五六'[d.getUTCDay()]
}
export const labels: Record<string,string> = {
  '000001.SH':'上证指数','399001.SZ':'深证成指','399006.SZ':'创业板指','899050.BJ':'北证50',
  '000300.SH':'沪深300','000688.SH':'科创50','000016.SH':'上证50','000905.SH':'中证500'
}
