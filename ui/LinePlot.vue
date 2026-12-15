<script setup lang="ts">
import { computed,ref } from 'vue'
import { pct } from './core'
const props=defineProps<{values:number[],base?:number[],days?:string[],label:string}>()
const hover=ref<number>()
const bounds=computed(()=>{
  const data=[...props.values,...(props.base||[]),...(props.base?[0]:[])]
  const lo=Math.min(...data),hi=Math.max(...data)
  return {lo,span:hi-lo||1}
})
const x=(i:number)=>i*600/Math.max(props.values.length-1,1)
const y=(n:number)=>100-92*(n-bounds.value.lo)/bounds.value.span
const points=(arr:number[])=>arr.map((v,i)=>x(i)+','+y(v)).join(' ')
const line=computed(()=>points(props.values))
function move(e:MouseEvent){
  if(!props.days)return
  const box=(e.currentTarget as HTMLElement).getBoundingClientRect()
  hover.value=Math.min(props.values.length-1,Math.max(0,Math.round((e.clientX-box.left)/box.width*(props.values.length-1))))
}
</script>
<template>
 <div class="plot" :class="{compare:base}" @mousemove="move" @mouseleave="hover=undefined" role="img" :aria-label="label">
  <svg viewBox="0 0 600 108" preserveAspectRatio="none">
    <polygon v-if="!base" :points="'0,108 '+line+' 600,108'" fill="currentColor" opacity=".09"/>
    <line v-if="base" x1="0" x2="600" :y1="y(0)" :y2="y(0)" stroke="#b7c8ce" stroke-dasharray="4 5"/>
    <polyline v-if="base" :points="points(base)" stroke="var(--benchmark-line)" fill="none" stroke-width="1.7" vector-effect="non-scaling-stroke"/>
    <polyline :points="line" stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none" vector-effect="non-scaling-stroke"/>
    <line v-if="hover!=null" :x1="x(hover)" :x2="x(hover)" y1="0" y2="108" stroke="currentColor" opacity=".42"/>
  </svg>
  <span v-if="hover!=null&&days&&base" :style="x(hover)>300?{left:'10px'}:{right:'10px'}">{{days[hover]}}　策略 {{pct(values[hover])}}　持有 {{pct(base[hover])}}</span>
 </div>
</template>
<style scoped>
.plot{height:48px;position:relative;min-width:0;color:var(--teal);animation:reveal .5s ease-out}
svg{width:100%;height:100%;display:block}
.plot.trend{color:var(--close-line)}
.compare{color:var(--strategy-line);height:190px;cursor:crosshair;background:repeating-linear-gradient(transparent,transparent 46px,#edf2f5 46px,#edf2f5 47px)}
span{position:absolute;top:2px;font-size:12px;border-radius:6px;color:#fff;background:#16364aee;padding:7px 10px;pointer-events:none}
@keyframes reveal{from{clip-path:inset(0 100% 0 0)}to{clip-path:inset(0 0 0 0)}}
</style>
