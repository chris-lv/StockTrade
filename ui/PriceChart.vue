<script setup lang="ts">
import { ref, watch, onMounted, onBeforeUnmount, computed } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart, CandlestickChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, DataZoomComponent, AxisPointerComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { ChartCandlestick, ChartSpline, RefreshCw } from 'lucide-vue-next'
import { chart, selected, labels, price, pct, tone, fmt, working, send, stamp } from './core'
use([LineChart,CandlestickChart,BarChart,GridComponent,TooltipComponent,DataZoomComponent,AxisPointerComponent,CanvasRenderer])

const mode = ref<'line'|'candle'>('candle')
const period=ref(60)
const el=ref<HTMLDivElement>()
const code=computed(()=>chart.value?.code||'000001.SH')
const rows=computed(()=>chart.value?.rows||[])
const ma=(count:number)=>rows.value.map((_,i,arr)=>i<count-1?null:
  Number((arr.slice(i-count+1,i+1).reduce((n,r)=>n+r[2],0)/count).toFixed(3)))
const days=computed(()=>[5,10,20].map((n,i)=>({name:'MA'+n,values:ma(n),color:['#d69424','#6286dd','#9966ca'][i]})))
let instance:ECharts|undefined
let observer:ResizeObserver
const rise='#df4852',fall='#07936c'
function paint(){
  if(!instance)return
  const data=rows.value.slice(-period.value)
  if(!data.length){instance.clear();return}
  const line=mode.value==='line'
  const base={type:'category',data:data.map(d=>d[0]),axisTick:{show:false},
    axisLine:{show:false},axisLabel:{show:false},boundaryGap:!line}
  const axis={scale:true,position:'right',splitNumber:4,axisLabel:{color:'#87949f',fontSize:10},
    splitLine:{lineStyle:{color:'#e9edf1',type:'dashed'}}}
  const color=data[data.length-1][2]>=data[0][2]?rise:fall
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
        return r?r[0]+'\n开盘  '+r[1]+'     收盘  '+r[2]+'\n最高  '+r[3]+'     最低  '+r[4]+'\n成交量  '+fmt(r[5],0)+' 手':''
      }},
    axisPointer:{link:[{xAxisIndex:'all'}],label:{show:false}},
    xAxis:[base,{...base,gridIndex:1,axisLabel:{show:true,color:'#87949f',fontSize:10,hideOverlap:true,
      interval:Math.max(1,Math.ceil(data.length/6)-1),formatter:(s:string)=>s.slice(5)}}],
    yAxis:[axis,{...axis,gridIndex:1,splitNumber:1,min:0,axisLabel:{...axis.axisLabel,formatter:(v:number)=>v>=10000?Math.round(v/10000)+'万':v}}],
    dataZoom:[{type:'inside',xAxisIndex:[0,1],zoomOnMouseWheel:'ctrl',minValueSpan:5}],
    series:[serie,...(!line?days.value.map(d=>({name:d.name,type:'line',showSymbol:false,
      data:d.values.slice(-period.value),lineStyle:{color:d.color,width:1.3},silent:true})):[]),
      {name:'成交量',type:'bar',xAxisIndex:1,yAxisIndex:1,barMaxWidth:14,
        data:data.map(r=>({value:r[5],itemStyle:{color:(r[2]>=r[1]?rise:fall)+'99'}}))}]
  },true)
}
watch([chart,mode,period],paint,{flush:'post'})
onMounted(()=>{
  instance=init(el.value!)
  observer=new ResizeObserver(()=>instance?.resize())
  observer.observe(el.value!)
  paint()
})
onBeforeUnmount(()=>{observer?.disconnect();instance?.dispose()})
</script>

<template>
  <article class="panel chart-panel">
    <div class="between wrap">
      <div class="row">
        <h2>{{ selected?.name||labels[code]||code }}</h2>
        <span class="muted numeric">{{ code }}</span>
        <button class="icon" title="更新日线" @click="send('chart',{code})"><RefreshCw :class="{spin:working('chart.'+code)}" :size="14"/></button>
      </div>
      <div class="row gap">
        <div class="segment"><button v-for="n in [20,60,120,180]" :key="n" :class="{active:period===n}" @click="period=n">{{ n }}日</button></div>
        <div class="segment">
          <button title="日 K 线" :class="{active:mode==='candle'}" @click="mode='candle'"><ChartCandlestick :size="16"/></button>
          <button title="价格走势" :class="{active:mode==='line'}" @click="mode='line'"><ChartSpline :size="16"/></button>
        </div>
      </div>
    </div>
    <div class="row legends wrap">
      <b :class="tone(selected?.pct)">{{ price(selected?.price) }}　{{ pct(selected?.pct) }}</b>
      <template v-if="mode==='candle'"><span v-for="d in days" :key="d.name" :style="{color:d.color}">{{ d.name }}　{{ d.values.at(-1)??'—' }}</span></template>
    </div>
    <div class="chart">
      <div ref="el" class="canvas"></div>
      <div class="over" v-if="!rows.length">{{ working('chart.'+code)?'正在读取日线…':'暂无日线，可点击刷新重试' }}</div>
    </div>
    <div class="between tiny muted wrap" v-if="rows.length">
      <span>{{chart?.source||'腾讯行情'}} · {{chart?.cached?'缓存 · ':''}}{{chart?.mode}}日线　{{rows.at(-1)?.[0]}}
        {{rows.at(-1)?.[0]===chart?.time.slice(0,10) && (chart?.time.slice(11,16)||'')<'15:00'?'（获取时未收盘）':''}}</span>
      <span>获取于 {{ stamp(chart?.time) }}</span>
    </div>
    <p class="tiny warn" v-if="chart?.issue">{{chart.issue}}</p>
  </article>
</template>
