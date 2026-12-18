<script setup lang="ts">
import { ref, watch, onMounted, onBeforeUnmount, computed } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart, CandlestickChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, DataZoomComponent, AxisPointerComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { RefreshCw, SlidersHorizontal } from 'lucide-vue-next'
import IntradayChart from './IntradayChart.vue'
import { chart, selected, labels, price, pct, tone, fmt, working, send, stamp, state, evaluateLines, useIntraday,
  type ChartStyle, type LineResult } from './core'
use([LineChart,CandlestickChart,BarChart,GridComponent,TooltipComponent,DataZoomComponent,AxisPointerComponent,CanvasRenderer])

const props=defineProps<{preview?:ChartStyle}>()
const emit=defineEmits<{settings:[],evaluated:[lines:LineResult[]]}>()
const style=computed(()=>props.preview??state.value!.config.chartStyle)
const colors=computed(()=>style.value.colors)
const mode = ref<'intraday'|'line'|'candle'>('candle')
const period=ref(60)
const el=ref<HTMLDivElement>()
const code=computed(()=>chart.value?.code||'000001.SH')
const minutes=computed(()=>!props.preview&&mode.value==='intraday')
const {data,refresh,loading}=useIntraday(code,minutes)
const rows=computed(()=>chart.value?.rows||[])
const ma=(count:number)=>rows.value.map((_,i,arr)=>i<count-1?null:
  Number((arr.slice(i-count+1,i+1).reduce((n,r)=>n+r[2],0)/count).toFixed(3)))
const results=ref<LineResult[]>([])
const expressions=computed(()=>JSON.stringify(style.value.lines.map(d=>d.expression)))
// 只在日线或公式变化时重新计算，切换标的后丢弃晚到的旧结果。
watch([chart,expressions],(_,__,onCleanup)=>{
  results.value=[]
  emit('evaluated',[])
  if(!style.value.lines.length)return
  let active=true
  const timer=window.setTimeout(()=>evaluateLines(JSON.parse(expressions.value),response=>{
    if(!active)return
    results.value=response
    emit('evaluated',response)
  }),props.preview?160:0)
  onCleanup(()=>{active=false;clearTimeout(timer)})
},{immediate:true})
const curves=computed(()=>{
  const fixed=mode.value==='candle'?([5,10,20] as const).map(n=>({
    name:'MA'+n,values:ma(n),color:colors.value[('ma'+n) as 'ma5'|'ma10'|'ma20'],custom:false
  })):[]
  const custom=style.value.lines.flatMap((d,i)=>{
    const series=results.value[i]
    if(!d.enabled||(d.code&&d.code!==code.value)||!series||series.error)return []
    return [{name:d.name.replace(/[{}|\r\n]/g,'')||'公式线',values:series.values,color:d.color,custom:true}]
  })
  return [...fixed,...custom]
})
function valueText(n?:number|null){
  return n==null?'—':String(Number(n.toFixed(4)))
}
let instance:ECharts|undefined
let observer:ResizeObserver
function paint(){
  if(!instance||minutes.value)return
  const {rise,fall,close}=colors.value
  const data=rows.value.slice(-period.value)
  if(!data.length){instance.clear();return}
  const line=mode.value==='line'
  const base={type:'category',data:data.map(d=>d[0]),axisTick:{show:false},
    axisLine:{show:false},axisLabel:{show:false},boundaryGap:!line}
  const axis={scale:true,position:'right',splitNumber:4,axisLabel:{color:'#87949f',fontSize:10},
    splitLine:{lineStyle:{color:'#e9edf1',type:'dashed'}}}
  const color=style.value.follow?(data[data.length-1][2]>=data[0][2]?rise:fall):close
  const lines=curves.value.map(d=>({...d,values:d.values.slice(-period.value)}))
  const serie=line?{type:'line',name:'收盘价',showSymbol:false,lineStyle:{width:2,color},
      itemStyle:{color},data:data.map(r=>r[2]),areaStyle:{color:{type:'linear',x:0,y:0,x2:0,y2:1,
        colorStops:[{offset:0,color:color+'4a'},{offset:1,color:color+'02'}]}}}:
    {type:'candlestick',name:'日 K',data:data.map(r=>[r[1],r[2],r[4],r[3]]),
      itemStyle:{color:rise,color0:fall,borderColor:rise,borderColor0:fall}}
  instance.setOption({
    animation:false,
    grid:[{left:8,right:66,top:9,height:'64%'},{left:8,right:66,top:'73%',height:'17%'}],
    tooltip:{trigger:'axis',confine:true,backgroundColor:'#172736',borderWidth:0,
      textStyle:{color:'white',fontSize:12},axisPointer:{type:'cross'},renderMode:'richText',
      formatter:(items:{dataIndex:number}[])=>{
        const r=data[items[0]?.dataIndex]
        if(!r)return ''
        const indicators=lines.map(d=>d.name+'  '+valueText(d.values[items[0].dataIndex]))
        return [r[0],'开盘  '+r[1]+'     收盘  '+r[2],'最高  '+r[3]+'     最低  '+r[4],
          '成交量  '+fmt(r[5],0)+' 手',...indicators].join('\n')
      }},
    axisPointer:{link:[{xAxisIndex:'all'}],label:{show:false}},
    xAxis:[base,{...base,gridIndex:1,axisLabel:{show:true,color:'#87949f',fontSize:10,hideOverlap:true,
      interval:Math.max(1,Math.ceil(data.length/6)-1),formatter:(s:string)=>s.slice(5)}}],
    yAxis:[axis,{...axis,gridIndex:1,splitNumber:1,min:0,axisLabel:{...axis.axisLabel,formatter:(v:number)=>v>=10000?Math.round(v/10000)+'万':v}}],
    dataZoom:[{type:'inside',xAxisIndex:[0,1],zoomOnMouseWheel:'ctrl',minValueSpan:5}],
    series:[serie,...lines.map(d=>({name:d.name,type:'line',showSymbol:false,connectNulls:false,
      data:d.values,lineStyle:{color:d.color,width:d.custom?1.8:1.3,type:d.custom?'dashed':'solid'},silent:true})),
      {name:'成交量',type:'bar',xAxisIndex:1,yAxisIndex:1,barMaxWidth:14,
        data:data.map(r=>({value:r[5],itemStyle:{color:(r[2]>=r[1]?rise:fall)+'99'}}))}]
  },true)
}
// 常规行情快照也会刷新配置对象，按内容监听以保留用户当前缩放。
watch([chart,mode,period,results,()=>JSON.stringify(style.value)],paint,{flush:'post'})
onMounted(()=>{
  instance=init(el.value!)
  observer=new ResizeObserver(()=>{if(!minutes.value)instance?.resize()})
  observer.observe(el.value!)
  paint()
})
onBeforeUnmount(()=>{observer?.disconnect();instance?.dispose()})
</script>

<template>
  <article class="panel chart-panel" :class="{preview}" :style="{'--rise':colors.rise,'--fall':colors.fall}">
    <div class="between wrap">
      <div class="row">
        <h2>{{ selected?.name||labels[code]||code }}</h2>
        <span class="muted numeric">{{ code }}</span>
        <button v-if="minutes" class="icon" title="更新分时" aria-label="更新分时" :disabled="loading" @click="refresh()"><RefreshCw :class="{spin:loading}" :size="14"/></button>
        <button v-else-if="!preview" class="icon" title="更新日线" aria-label="更新日线" @click="send('chart',{code})"><RefreshCw :class="{spin:working('chart.'+code)}" :size="14"/></button>
        <span v-else class="badge">预览</span>
      </div>
      <div class="row gap wrap">
        <div v-if="!preview&&!minutes" class="segment"><button v-for="n in [20,60,120,180]" :key="n" :class="{active:period===n}" @click="period=n">{{ n }}日</button></div>
        <div class="segment" role="group" aria-label="图表类型">
          <button v-if="!preview" title="分时" :aria-pressed="minutes" :class="{active:minutes}" @click="mode='intraday'">分时</button>
          <button title="日 K 线" :aria-pressed="mode==='candle'" :class="{active:mode==='candle'}" @click="mode='candle'">日 K</button>
          <button title="价格走势" :aria-pressed="mode==='line'" :class="{active:mode==='line'}" @click="mode='line'">日线走势</button>
        </div>
        <button v-if="!preview" class="icon" title="图表配色与公式线" aria-label="图表配色与公式线" @click="emit('settings')"><SlidersHorizontal :size="16"/></button>
      </div>
    </div>
    <IntradayChart v-if="minutes" :data="data" :loading="loading" :appearance="style"/>
    <div v-show="!minutes" class="row legends wrap">
      <b :class="tone(selected?.pct)">{{ price(selected?.price) }}　{{ pct(selected?.pct) }}</b>
      <span v-for="(d,i) in curves" :key="i" :style="{color:d.color}">{{d.custom?'┄ ':''}}{{d.name}}　{{valueText(d.values.at(-1))}}</span>
    </div>
    <div v-show="!minutes" class="chart">
      <div ref="el" class="canvas"></div>
      <div class="over" v-if="!rows.length">{{ working('chart.'+code)?'正在读取日线…':preview?'请先在行情详情加载日线':'暂无日线，可点击刷新重试' }}</div>
    </div>
    <div class="between tiny muted wrap" v-if="!minutes&&rows.length">
      <span>{{chart?.source||'腾讯行情'}} · {{chart?.cached?'缓存 · ':''}}{{chart?.mode}}日线　{{rows.at(-1)?.[0]}}
        {{rows.at(-1)?.[0]===chart?.time.slice(0,10) && (chart?.time.slice(11,16)||'')<'15:00'?'（获取时未收盘）':''}}</span>
      <span>获取于 {{ stamp(chart?.time) }}</span>
    </div>
    <p class="tiny warn" v-if="!minutes&&chart?.issue">{{chart.issue}}</p>
  </article>
</template>
