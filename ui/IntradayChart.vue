<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, AxisPointerComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { fmt, pct, stamp, tone, type ChartStyle, type IntradayData } from './core'
use([LineChart,BarChart,GridComponent,TooltipComponent,AxisPointerComponent,CanvasRenderer])

const props=defineProps<{data?:IntradayData,loading:boolean,appearance:ChartStyle}>()
const colors=computed(()=>props.appearance.colors)
const last=computed(()=>props.data?.rows.at(-1))
const prev=computed(()=>props.data?.prev)
const forming=computed(()=>{
  // 源数据用分钟结束时刻作标签，最后一条有时仍在更新。
  const d=props.data,clock=d?.asOf||d?.time
  return !!(clock&&last.value&&d?.day===clock.slice(0,10)&&last.value[0]>clock.slice(11,16))
})
const change=computed(()=>last.value&&prev.value?(last.value[1]/prev.value-1)*100:null)
const lineColor=computed(()=>props.appearance.follow&&change.value?
  change.value>0?colors.value.rise:colors.value.fall:colors.value.close)
const digits=computed(()=>{
  const fractional=(v:number)=>Math.abs(v*100-Math.round(v*100))>1e-6
  return fractional(prev.value||0)||props.data?.rows.some(r=>fractional(r[1]))?3:2
})
const el=ref<HTMLDivElement>()
let plot:ECharts|undefined
let observer:ResizeObserver

// 交易时段固定，午休两端分别保留。行情缺口和未到达的时段不补值。
const times=Array.from({length:242},(_,i)=>{
  const minute=i<=120?570+i:780+i-121
  return String(Math.floor(minute/60)).padStart(2,'0')+':'+String(minute%60).padStart(2,'0')
})
const ticks=['09:30','10:30','11:30','14:00','15:00']
function lots(v:number){
  if(v>=1e8)return Number((v/1e8).toFixed(1))+'亿'
  if(v>=1e4)return Number((v/1e4).toFixed(v>=1e7?0:1))+'万'
  return fmt(v,0)
}
function paint(){
  if(!plot)return
  const d=props.data
  if(!d?.rows.length){plot.clear();return}
  const byTime=new Map(d.rows.map(r=>[r[0],r]))
  const points=times.map(t=>byTime.get(t))
  const base=d.prev
  const {rise,fall,ma5}=colors.value
  const priceColor=lineColor.value
  const prices=d.rows.flatMap(r=>r[3]==null?[r[1]]:[r[1],r[3]])
  const hi=Math.max(...prices),lo=Math.min(...prices)
  // 以昨收为中线并保持价格与百分比刻度对齐。缺失昨收时只绘价格轴。
  const unit=10**digits.value
  const center=base??Math.round((hi+lo)*unit/2)/unit
  const span=Math.max(hi-center,center-lo,center*.0004)
  const step=Math.ceil(span*unit/2)/unit
  const axis={scale:true,min:center-step*2,max:center+step*2,interval:step,
    axisLine:{show:false},axisTick:{show:false},axisPointer:{label:{show:false}}}
  const labelColor=(v:number)=>!base||Math.abs(v-base)<1e-7?'#728493':v>base?rise:fall
  const timeAxis={type:'category',data:times,boundaryGap:false,axisLine:{show:false},axisTick:{show:false},
    splitLine:{show:true,interval:(_:number,t:string)=>ticks.includes(t),lineStyle:{color:'#edf1f4'}}}
  const grid={left:64,right:base?60:24}
  const label={fontSize:11,color:'#728493'}
  const priceSeries=points.map((r,i)=>{
    if(!r)return null
    // 首个报价或孤立点也应可见。
    if(!points[i+1]&&(!points[i-1]||r===last.value))return {value:r[1],symbolSize:5}
    return r[1]
  })
  plot.setOption({
    animation:false,
    grid:[{...grid,top:12,height:'62%'},{...grid,top:'73%',bottom:23}],
    axisPointer:{link:[{xAxisIndex:'all'}],label:{show:false}},
    tooltip:{trigger:'axis',confine:true,backgroundColor:'#172736',borderWidth:0,
      textStyle:{color:'white',fontSize:12},axisPointer:{type:'cross'},renderMode:'richText',
      formatter:(items:{dataIndex:number}[])=>{
        const i=items[0]?.dataIndex,r=points[i]
        if(!r)return ''
        return [d.day+'　'+r[0]+(r===last.value&&forming.value?'（形成中）':''),'价格　'+fmt(r[1],digits.value),
          ...(base?['涨跌幅　'+pct((r[1]/base-1)*100)]:[]),
          ...(r[3]!=null?['成交均价　'+fmt(r[3],3)]:[]),
          '分钟量　'+(r[2]==null?'—':fmt(r[2],0)+' 手')].join('\n')
      }},
    xAxis:[{...timeAxis,axisLabel:{show:false},axisPointer:{label:{show:false}}},
      {...timeAxis,gridIndex:1,axisLabel:{...label,interval:(_:number,t:string)=>ticks.includes(t),
        hideOverlap:true,formatter:(t:string)=>t==='11:30'?'11:30 / 13:00':t}}],
    yAxis:[
      {...axis,position:'left',axisLabel:{...label,color:labelColor,formatter:(v:number)=>fmt(v,digits.value)},
        splitLine:{lineStyle:{color:'#e6ebef',type:'dashed'}}},
      {...axis,show:!!base,position:'right',splitLine:{show:false},
        axisLabel:{...label,color:labelColor,formatter:(v:number)=>base?pct(Math.abs(v-base)<1e-7?0:(v/base-1)*100):''}},
      {gridIndex:1,min:0,minInterval:1,splitNumber:1,axisLabel:{...label,formatter:lots},
        splitLine:{show:false}}
    ],
    series:[
      ...(base?[{type:'line',data:times.map(()=>base),showSymbol:false,silent:true,tooltip:{show:false},
        itemStyle:{color:'#9aabb7'},
        lineStyle:{color:'#9aabb7',width:1,type:'dashed'},z:1}]:[]),
      {name:'分时',type:'line',data:priceSeries,connectNulls:false,symbol:'circle',showAllSymbol:true,symbolSize:0,
        lineStyle:{color:priceColor,width:1.7},itemStyle:{color:priceColor},z:3,
        areaStyle:{color:{type:'linear',x:0,y:0,x2:0,y2:1,
          colorStops:[{offset:0,color:priceColor+'32'},{offset:1,color:priceColor+'02'}]}}},
      {name:'成交均价',type:'line',showSymbol:false,connectNulls:false,itemStyle:{color:ma5},lineStyle:{color:ma5,width:1.4},
        data:points.map(r=>r?.[3]??null)},
      {name:'分钟量',type:'bar',xAxisIndex:1,yAxisIndex:2,barWidth:'80%',barMinWidth:1,
        data:points.map((r,i)=>{
          if(!r||r[2]==null)return null
          const before=i?points[i-1]?.[1]:base
          const color=!before||r[1]===before?'#8b9ca9':r[1]>before?rise:fall
          return {value:r[2],itemStyle:{color:color+'ae'}}
        })}
    ]
  },true)
}
watch([()=>props.data,()=>JSON.stringify(props.appearance)],paint,{flush:'post'})
onMounted(()=>{
  plot=init(el.value!)
  observer=new ResizeObserver(()=>plot?.resize())
  observer.observe(el.value!)
  paint()
})
onBeforeUnmount(()=>{observer?.disconnect();plot?.dispose()})
</script>

<template>
  <div v-if="last" class="row legends wrap">
    <span class="row gap"><i :style="{background:lineColor}"/>分时 <b :class="tone(change)">{{fmt(last[1],digits)}}<template v-if="change!=null">　{{pct(change)}}</template></b></span>
    <span v-if="last[3]!=null" class="row gap"><i :style="{background:colors.ma5}"/>均价 {{fmt(last[3],3)}}</span>
    <span v-if="prev" class="row gap"><i class="base"/>昨收 {{fmt(prev,digits)}}</span>
    <span class="muted">分钟量（手）</span>
  </div>
  <div class="chart intraday">
    <div ref="el" class="canvas" role="img" aria-label="分时价格与分钟成交量"></div>
    <div class="over" v-if="!last" role="status">{{loading?'正在读取分时…':data?.issue||'暂无分时数据，可点击刷新重试'}}</div>
  </div>
  <div v-if="data&&last" class="between tiny muted wrap">
    <span>{{data.source}} · <b v-if="data.cached" class="warn">缓存 · </b>{{data.day}}　分时至 {{last[0]}}<template v-if="forming">（形成中）</template></span>
    <span><template v-if="data.asOf">报价 {{data.asOf.slice(11,19)}}　</template>获取于 {{stamp(data.time)}}</span>
  </div>
  <p class="tiny warn" v-if="last&&data?.issue">{{data.issue}}</p>
</template>

<style scoped>
.legends{gap:6px 16px}
.legends i{display:inline-block;width:14px;height:2px;border-radius:1px}
.legends .base{border-top:1px dashed #8b9ca9;height:0}
.over{text-align:center;padding:0 12px}
</style>
