<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import {
  ArrowLeft, ChartNoAxesCombined, ChevronLeft, ChevronRight, HardDrive, ListChecks, Plus, SlidersHorizontal
} from 'lucide-vue-next'
import { money, pct, price, ratio, send, signedMoney, state, tone, usePerformance } from './core'

use([LineChart,GridComponent,TooltipComponent,CanvasRenderer])
const emit=defineEmits<{back:[],configure:[]}>()
const data=usePerformance()
const time=(s:string)=>s.slice(0,19).replace('T',' ')
const index=ref(-1)
const segment=computed(()=>data.value?.segments.at(index.value))
const points=computed(()=>segment.value?.points||[])
const last=computed(()=>points.value.at(-1))
const mode=ref<'assets'|'profit'>('assets')
const el=ref<HTMLDivElement>()
let plot:ECharts|undefined

// 样本不足时图表容器会被移除，切换区间后重新绑定尺寸监听。
watch(el,(target,_,cleanup)=>{
  if(!target)return
  plot=init(target)
  const observer=new ResizeObserver(()=>plot?.resize())
  observer.observe(target)
  const stop=watch([points,mode],paint,{immediate:true})
  cleanup(()=>{stop();observer.disconnect();plot?.dispose();plot=undefined})
},{flush:'post'})
// 同日可能多次估值，横轴按采样顺序排列，不插入缺失日期。
function paint(){
  const rows=points.value
  if(!plot||rows.length<2)return
  const color='#087d64'
  const sameDay=rows[0].time.slice(0,10)===rows.at(-1)!.time.slice(0,10)
  plot.setOption({
    animationDuration:250,grid:{left:8,right:22,top:12,bottom:8,containLabel:true},
    tooltip:{trigger:'axis',confine:true,renderMode:'richText',backgroundColor:'#172f40',borderWidth:0,
      textStyle:{color:'white',fontSize:12},formatter:(items:{dataIndex:number}[])=>{
        const p=rows[items[0]?.dataIndex]
        if(!p)return ''
        return [time(p.time)+'　'+p.source,'总资产　'+money(p.assets)+' 元','本金　'+money(p.principal)+' 元',
          '累计净转入　'+signedMoney(p.flow)+' 元','累计盈亏　'+signedMoney(p.profit)+' 元',
          '区间收益率　'+pct(p.rate)].join('\n')
      }},
    xAxis:{type:'category',data:rows.map(p=>time(p.time)),boundaryGap:false,
      axisLine:{show:false},axisTick:{show:false},axisLabel:{color:'#728493',fontSize:11,hideOverlap:true,
        formatter:(s:string)=>sameDay?s.slice(11):s.slice(5,16)}},
    yAxis:{type:'value',scale:true,splitNumber:4,minInterval:1,axisLabel:{color:'#728493',fontSize:11,formatter:money},
      splitLine:{lineStyle:{type:'dashed',color:'#e2e8eb'}}},
    series:[{type:'line',data:rows.map(p=>p[mode.value]),showSymbol:rows.length<=24,symbol:'circle',
      symbolSize:6,itemStyle:{color},lineStyle:{color,width:2},areaStyle:{color:{type:'linear',x:0,y:0,x2:0,y2:1,
        colorStops:[{offset:0,color:color+'38'},{offset:1,color:color+'02'}]}}}]
  })
}

const filters={all:'全部',buy:'买入',sell:'卖出',in:'转入',out:'转出'}
const filter=ref<keyof typeof filters>('all')
const page=ref(0)
const pageSize=10
const entries=computed(()=>data.value?.entries||[])
const filtered=computed(()=>filter.value==='all'?entries.value:entries.value.filter(m=>m.kind===filter.value))
const visible=computed(()=>filtered.value.slice(page.value*pageSize,(page.value+1)*pageSize))
const pages=computed(()=>Math.ceil(filtered.value.length/pageSize))
watch(filter,()=>page.value=0)
// 汇总始终取全量流水，费用已体现在买入成本和卖出现金中。
const totals=computed(()=>entries.value.reduce((t,m)=>{
  if(m.kind==='in')t.in+=m.cash
  if(m.kind==='out')t.out-=m.cash
  t.fees+=m.fees??0
  if(m.realized!=null){
    t.realized+=m.realized
    t.sales++
  }
  return t
},{in:0,out:0,fees:0,realized:0,sales:0}))
</script>

<template>
  <div class="between wrap">
    <div class="row wrap">
      <button class="text" @click="emit('back')"><ArrowLeft :size="16"/>返回自选与持仓</button>
      <span class="row muted small"><HardDrive :size="14"/>仅本机 · 不含模拟交易</span>
    </div>
    <div class="row">
      <button class="secondary" @click="emit('configure')"><SlidersHorizontal :size="16"/>仓位设置</button>
      <button v-if="state?.funds?.mode==='auto'" class="primary" :disabled="!data?.canMark" @click="index=-1;send('markPerformance')">
        <Plus :size="16"/>记录当前估值
      </button>
    </div>
  </div>
  <div v-if="!data" class="panel empty">正在读取本机账本…</div>
  <template v-else>
    <article class="panel stack tight">
      <div class="between wrap">
        <div class="row wrap">
          <h2 class="row"><ChartNoAxesCombined :size="18"/>资金曲线</h2>
          <span class="badge">{{points.length}} 个估值点</span>
          <select v-if="data.segments.length>1" v-model="index" aria-label="选择估值区间">
            <option :value="-1">最新区间</option>
            <option v-for="(item,i) in data.segments.slice(0,-1)" :key="i" :value="i">
              第 {{i+1}} 段 · {{time(item.points[0].time)}} 起
            </option>
          </select>
        </div>
        <div v-if="points.length>1" class="segment">
          <button :class="{active:mode==='assets'}" @click="mode='assets'">总资产</button>
          <button :class="{active:mode==='profit'}" @click="mode='profit'">扣除转账后盈亏</button>
        </div>
      </div>
      <p v-if="last" class="small">
        {{time(points[0].time)}} 起<template v-if="points.length>1">，截至 {{time(last.time)}}</template>
        · {{last.source}} <template v-if="segment?.reason">· 区间起点（{{segment.reason}}）</template>
      </p>
      <div v-if="last&&points.length>1" class="lab-numbers">
        <div><small>期末总资产（元）</small><b>{{money(last.assets)}}</b></div>
        <div><small>区间净转入（元）</small><b>{{signedMoney(last.flow)}}</b></div>
        <div><small>区间盈亏（元）</small><b :class="tone(last.profit)">{{signedMoney(last.profit)}}</b></div>
        <div><small>区间收益率</small><b :class="tone(last.rate)">{{pct(last.rate)}}</b></div>
        <div><small>最大回撤幅度</small><b>{{ratio(last.drawdown==null?null:Math.abs(last.drawdown))}}</b></div>
      </div>
      <div v-if="points.length>1" ref="el" class="curve" role="img"
        :aria-label="(mode==='assets'?'总资产':'区间盈亏')+'曲线，单位为元，按估值顺序展示'"></div>
      <div v-else class="empty">
        <ChartNoAxesCombined :size="30"/>
        <h3>{{last?'起点总资产 '+money(last.assets)+' 元':'尚未记录估值'}}</h3>
        <p>同一区间至少需要两个估值点。历史流水可在下方复盘，缺失的资产估值不会回填。</p>
      </div>
      <div class="between wrap">
        <p>{{data.hint}}</p>
        <details>
          <summary>如何计算区间表现</summary>
          <p>区间盈亏等于期末总资产减期初总资产，再减净转入。相邻估值间按期初转入、期末转出估算收益率，逐段复合后计算最大回撤。</p>
          <p>横轴按估值顺序等距排列，单位为元。校准或补录可能开启新区间，各区间独立计算。</p>
        </details>
      </div>
    </article>
    <article class="panel stack tight">
      <div class="between wrap">
        <div class="row wrap"><h2 class="row"><ListChecks :size="18"/>交易复盘</h2>
          <span class="badge">全部流水 {{entries.length}} 笔</span>
        </div>
        <p>以下汇总涵盖全部记账记录，独立于上方估值区间和明细筛选。</p>
      </div>
      <template v-if="entries.length">
        <div class="lab-numbers">
          <div><small>转入（元）</small><b>{{money(totals.in)}}</b></div>
          <div><small>转出（元）</small><b>{{money(totals.out)}}</b></div>
          <div><small>净转入（元）</small><b>{{signedMoney(totals.in-totals.out)}}</b></div>
          <div><small>成交费用（元）</small><b>{{money(totals.fees)}}</b></div>
          <div><small>已实现盈亏（元） · 卖出 {{totals.sales}} 笔</small>
            <b :class="tone(totals.realized)">{{totals.sales?signedMoney(totals.realized):'—'}}</b>
          </div>
        </div>
        <div class="between wrap">
          <div class="segment">
            <button v-for="(name,key) in filters" :key="key" :class="{active:filter===key}" @click="filter=key">{{name}}</button>
          </div>
          <p class="small">按记账时间倒序 · 已实现盈亏按记录成本估算，费用已计入</p>
        </div>
        <div v-if="visible.length" class="ledger-table">
          <table>
            <thead><tr><th>发生日 / 记账时间</th><th>类型 / 标的</th><th>数量 × 价格</th><th>费用</th>
              <th>现金变动</th><th>变动后可用</th><th>已实现盈亏</th></tr></thead>
            <tbody>
              <tr v-for="m in visible" :key="m.time">
                <td>{{m.day}}<small>{{time(m.time)}}</small></td>
                <td><b>{{filters[m.kind]}} {{m.name}}</b><small>{{m.code}}</small></td>
                <td>{{m.code?m.quantity+' × '+price(m.price):'—'}}</td>
                <td>{{money(m.fees)}}</td><td>{{signedMoney(m.cash)}}</td><td>{{money(m.available)}}</td>
                <td :class="tone(m.realized)">{{signedMoney(m.realized)}}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="none">暂无{{filters[filter]}}记录</p>
        <div class="between wrap small muted" v-if="visible.length">
          <span>{{filtered.length}} 笔 · 金额单位为元</span>
          <div v-if="pages>1" class="row paginate">
            <button aria-label="上一页" :disabled="!page" @click="page--"><ChevronLeft :size="16"/></button>
            {{page+1}} / {{pages}}
            <button aria-label="下一页" :disabled="page+1>=pages" @click="page++"><ChevronRight :size="16"/></button>
          </div>
        </div>
      </template>
      <p v-else>在「自选与持仓」记录转账或买卖后，可在这里查看费用和已实现盈亏。</p>
    </article>
  </template>
</template>

<style scoped>
h2 svg,summary{color:var(--teal)}
summary{font-size:13px;font-weight:550}
details[open]{width:100%}
details p{margin-top:5px}
.curve{height:clamp(175px,23vh,275px);min-width:0}
.empty{min-height:145px;background:var(--hover);border-radius:12px;padding:12px}
.ledger-table{overflow-x:auto}
.ledger-table tr{cursor:default}
td:nth-child(2){max-width:155px;overflow-wrap:anywhere;white-space:normal}
.paginate{margin:0}
.none{text-align:center;padding:20px}
</style>
