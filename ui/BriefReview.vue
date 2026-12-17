<script setup lang="ts">
import {computed,shallowRef,watch} from 'vue'
import {ArrowRight,ChevronDown,ListChecks,RefreshCw} from 'lucide-vue-next'
import {state,send,working,price,pct,tone,type Report} from './core'
import {briefReview,type BriefReview} from './lab'

const props=defineProps<{study:NonNullable<Report['study']>}>()
const emit=defineEmits<{select:[id:number]}>()
const data=shallowRef<BriefReview>()
// 切换简报会重建本组件。其他简报补齐日线后的迟到回包不覆盖当前记录。
watch(briefReview,result=>{
  if(result?.id===props.study.id&&(!data.value||result.asOf>=data.value.asOf))data.value=result
},{flush:'sync'})
const busy=computed(()=>working('briefReview'))
const missing=computed(()=>data.value?.items.filter(({next})=>
  next.anchor&&next.day&&next.day<=data.value!.cutoff&&next.change==null).length||0)
function load(refresh=false){
  send('briefReview',{id:props.study.id,refresh})
}
// 桌面每次命令都会回传全量状态，只监听有意义的变化，普通复核只读本机。
watch([()=>props.study.id,()=>state.value?.at.slice(0,16),()=>state.value?.study?.id,
  ()=>state.value?.study?.items.map(r=>r.code+r.status).join('|'),
  ()=>state.value?.alerts[0]?.id,()=>state.value?.reports[0]?.id],()=>load(),{immediate:true})
const time=(s?:string)=>s?s.slice(0,19).replace('T',' '):'时间未记录'
const dailyPrice=(n?:number)=>n==null?'—':price(Math.round(n*10000))
// 此窗口仅用于放量信号，极小的增量不能舍入成持平。
const volumeText=(ratio:number)=>ratio<1.00005?'成交量略高于前 5 分钟':'成交量为前 5 分钟的 '+Number(ratio.toFixed(4))+' 倍'
</script>

<template>
  <div v-if="data" class="brief lift">
    <div class="between wrap">
      <h3 class="row gap"><ListChecks :size="17"/>计划复盘 <span class="small">{{data.active?'最新计划':'历史计划'}}</span></h3>
      <span class="small muted">复核于 {{time(data.asOf)}} 北京时间</span>
    </div>
    <p class="small">{{data.phase?'生成时段 · '+data.phase:'原时段未记录'}}
      <template v-if="data.items.some(r=>r.side==='buy')">　新仓窗口 {{study.day||'日期待核对'}} {{study.start}}–{{study.end}}</template>
      　目标收盘日 {{data.cutoff||'待核对'}}
    </p>
    <details v-if="data.related.length" class="related"
      :open="data.kind==='close'||['已收盘','沪深盘后'].includes(data.phase)||!data.items.length">
      <summary>关联简报 · {{data.related.length}} 份</summary>
      <div class="links">
        <button v-for="r in data.related" :key="r.id" @click="emit('select',r.id)">
          <span><strong>#{{r.id}} {{r.title}}</strong> · {{time(r.created)}} 生成</span>
          <span class="small">计划日 {{r.day||'待核对'}} · {{r.count}} 项 · {{r.signals}} 项有信号 · {{r.alerts}} 条提醒</span>
          <ArrowRight :size="15"/>
        </button>
      </div>
    </details>
    <p v-if="!data.items.length" class="decision">{{study.decision||'本次没有可复核的条件。'}}</p>
    <details v-for="r in data.items" :key="r.code" class="item">
      <summary>
        <div class="between wrap">
          <span class="row gap wrap"><span class="side">{{r.side==='hold'?'持仓':'候选'}}</span>
            <b>{{r.name}}</b><span class="small muted">{{r.code}}</span></span>
          <span class="status">{{r.status}}</span>
        </div>
        <div class="row small muted wrap">
          <span v-if="r.side==='buy'">观察区间 {{price(r.low)}}–{{price(r.high)}}</span>
          <span v-else>止损 {{price(r.stop)}} · 止盈 {{price(r.gain)}}</span>
          <span v-if="r.observations.some(o=>o.signal)" class="trigger">已观察到信号</span>
          <span>{{r.alerts.length?r.alerts.length+' 条提醒':'无提醒记录'}}</span>
          <span v-if="r.next.change!=null">次日 <strong :class="tone(r.next.change)">{{pct(r.next.change)}}</strong></span>
          <span v-else-if="r.next.anchor">{{r.next.note}}</span>
        </div>
        <ChevronDown :size="16"/>
      </summary>
      <div class="content-box lift">
        <div>
          <strong>原始依据</strong>　{{r.reason}}
          <p>原始报价 {{price(r.price)}} 元 · {{r.source||'来源未记录'}} · {{time(r.quoteTime)}}</p>
          <p v-if="r.side==='buy'">止损参考 {{price(r.stop)}} 元 · 止盈参考 {{price(r.gain)}} 元</p>
        </div>
        <div><strong>反例与风险</strong>　{{r.counter}}</div>
        <div>
          <strong>观察变化</strong> <span v-if="r.observations.length" class="small muted">保留关键记录和近期变化</span>
          <ol v-if="r.observations.length" class="records">
            <li v-for="(o,i) in r.observations" :key="i" :class="{signal:o.signal}">
              <time>{{time(o.time)}}</time>　{{o.label}}
              <p v-if="o.price!=null">报价 {{price(o.price)}} 元 · {{o.source||'来源未记录'}} · {{time(o.quoteTime)}}</p>
              <p v-if="o.window">{{o.window.start.slice(11,16)}}–{{o.window.end.slice(11,16)}} 分钟采样价
                {{price(o.window.low)}}–{{price(o.window.high)}} 元 · {{volumeText(o.window.ratio)}}</p>
            </li>
          </ol>
          <p v-else>没有留存观察记录，不能据此判断是否触发。</p>
        </div>
        <div>
          <strong>本机提醒</strong>
          <ol v-if="r.alerts.length" class="records">
            <li v-for="(a,i) in r.alerts" :key="i"><time>{{time(a.time)}}</time>　{{a.label}}</li>
          </ol>
          <p v-else>无提醒记录。相同提醒在冷却期内可能合并。</p>
        </div>
        <div class="next">
          <strong>次日对照</strong>
          <template v-if="r.next.anchor">　首次信号或提醒 {{r.next.anchor}}<template v-if="r.next.day"> → {{r.next.day}}</template></template>
          <div v-if="r.next.change!=null" class="row wrap">
            开盘 {{dailyPrice(r.next.open)}} 元 → 收盘 {{dailyPrice(r.next.close)}} 元
            <span class="change" :class="tone(r.next.change)">{{pct(r.next.change)}}</span>
          </div>
          <p v-else>{{r.next.note}}</p>
          <p v-if="r.next.time">{{r.next.source}} · {{r.next.mode}} · 采集于 {{time(r.next.time)}}</p>
        </div>
      </div>
    </details>
    <div v-if="missing" class="between wrap">
      <button class="soft" :disabled="busy" @click="load(true)"><RefreshCw :size="14" :class="{spin:busy}"/>{{busy?'更新中…':'更新次日日线'}}</button>
      <p class="small">仅向行情源发送 {{missing}} 个待补标的的代码，不调用 AI。</p>
    </div>
    <p v-if="data.items.length" class="small">观察和提醒只反映本机记录，无法确认送达或成交。次日涨跌按开盘至收盘计算，不代表账户收益。</p>
  </div>
</template>

<style scoped>
.brief{display:grid;gap:10px;grid-template-columns:minmax(0,1fr);overflow-wrap:anywhere}
.brief h3 span,.side{padding:2px 6px;border-radius:5px;background:#f0f4f6;color:#526d7e;font-weight:500}
.related{background:var(--hover);border-radius:9px;padding:10px 13px}
.related summary,.item summary{font-size:13px}
.links,.records{max-height:180px;overflow:auto}
.links{margin-top:6px}
.links button{width:100%;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 9px;text-align:left;padding:8px 4px;font-size:13px}
.links button:hover{color:var(--teal);background:var(--mint)}
.links span+span{color:#536f7f}
.links svg{grid-area:1 / 2 / 3 / 3;color:var(--teal)}
.item{border:1px solid var(--border);border-radius:10px}
.item summary{display:block;position:relative;padding:11px 36px 11px 13px;list-style:none;font-weight:400}
.item summary:hover,.item[open] summary{background:var(--hover);border-radius:inherit}
.item summary>svg{position:absolute;right:12px;top:calc(50% - 8px);transition:transform .2s}
.item[open] summary>svg{transform:rotate(180deg)}
.item summary>.row{margin-top:5px;gap:4px 14px;color:#536f7f}
.item b,.decision{color:var(--ink)}
.status{font-weight:550;color:#40596a}
.trigger{color:var(--teal);font-weight:550}
.side{font-size:12px}
.content-box{display:grid;gap:11px;padding:13px;font-size:13px;line-height:1.7}
.content-box strong{color:var(--teal)}
.records{margin:4px 0 0;padding:0 0 0 18px}
.records li{padding:2px 0}
.records li::marker{color:#becdd4;content:"●  "}
.records .signal::marker{color:var(--teal)}
time{color:#536f7f;font-size:12px}
.next{border-top:1px solid var(--border);padding-top:10px}
</style>
