<script setup lang="ts">
import { ref,computed,watch,onMounted } from 'vue'
import { RefreshCw,ScanSearch,ChevronLeft,ChevronRight,ArrowRight } from 'lucide-vue-next'
import { pool,send,state,working,price,tone,pct,amount,stamp,fmt } from './core'
defineEmits<{inspect:[code:string]}>()
const type=ref<'screen'|'liquid'>('screen')
const industry=ref('')
const search=ref(''), min=ref(1),max=ref(12),volume=ref(1),turn=ref(0),strength=ref(false)
const page=ref(1)
const sort=ref<'pct'|'amount'|'turnover'>('amount')
const load=()=>send('pool',{kind:type.value})
onMounted(load)
watch(type,()=>{industry.value='';load()})
const sample=computed(()=>pool.value?.kind===type.value?pool.value:undefined)
const busy=computed(()=>working(type.value==='screen'?'bao':'liquid'))
const screened=computed(()=>(sample.value?.rows||[]).filter(x=>
  (x.name+x.code).toLowerCase().includes(search.value.toLowerCase())
    && (!industry.value||x.standard+' / '+x.industry===industry.value)
    && x.pct!=null && x.pct>=min.value && x.pct<=max.value && (x.turnover||0)>=turn.value
    && (x.amount||0)>=volume.value*1e8 && (!strength.value|| (x.high&&x.low&&x.high>x.low&&
    (x.price/10000-x.low)/(x.high-x.low)>=0.8))).sort((a,b)=>(b[sort.value]||0)-(a[sort.value]||0)))
watch(screened,()=>{page.value=1})
function reset(){
  industry.value=''
  min.value=-100;max.value=500;volume.value=0;turn.value=0;strength.value=false;search.value=''
}
</script>

<template>
  <div class="between wrap">
    <div class="tabs">
      <button :class="{active:type==='screen'}" @click="type='screen'">盘后日线池</button>
      <button :class="{active:type==='liquid'}" @click="type='liquid'">盘中复核</button>
    </div>
    <button class="primary" :disabled="busy" @click="send('sync',{kind:type})">
      <RefreshCw :size="15" :class="{spin:busy}"/>{{busy?'正在同步…':type==='screen'?'同步最近日线':'更新候选行情'}}</button>
  </div>
  <article class="panel stack">
    <div class="between"><h2>量价条件</h2><button class="text" @click="reset">清空筛选</button></div>
    <div class="row fields screen-fields">
      <label>名称或代码<input v-model.trim="search" placeholder="在当前范围搜索"/></label>
      <label>涨幅下限 %<input v-model.number="min" type="number" step="0.5"/></label>
      <label>涨幅上限 %<input v-model.number="max" type="number" step="0.5"/></label>
      <label>最低成交额（亿）<input type="number" min="0" step="0.5" v-model.number="volume"/></label>
      <label>最低换手 %<input type="number" min="0" step="0.5" v-model.number="turn"/></label>
    </div>
    <div class="row wrap">
      <label class="row"><input type="checkbox" v-model="strength"/>价格位于当日振幅顶部 20%</label>
      <span class="muted">· {{type==='screen'?'剔除停牌及风险警示标的，15:00 起核对当日日线':'自选优先，再按日线池成交额补足至 100 只，含自选 ETF'}}</span>
    </div>
    <template v-if="type==='screen'">
      <div v-if="!sample?.day||sample.day!==state?.poolTarget" class="tip warn">目标 {{state?.poolTarget||'日期待确认'}} · {{state?.syncNote||'日线尚未齐备，旧数据仅供回看。'}}</div>
      <div v-if="sample?.industries.length" class="row wrap">
        <h3>行业强弱</h3>
        <select v-model="industry" aria-label="按行业筛选"><option value="">全部行业</option>
          <option v-for="g in sample.industries" :key="g.standard+g.name" :value="g.standard+' / '+g.name">{{g.name}} · {{pct(g.pct)}} · {{g.up}}/{{g.count}} 上涨</option>
        </select>
        <span class="muted small">分类 {{sample.industryDay}} · 按筛选前日涨幅等权排序，至少 10 只</span>
      </div>
      <p v-else>行业强弱 · {{sample?.day?'暂无足量同行业样本，可继续按量价筛选。':'同步日线后可按行业筛选。'}}</p>
    </template>
  </article>
  <article class="panel">
    <div class="between wrap header"><div class="row"><h2>筛选结果</h2><span class="badge">{{screened.length}} / {{sample?.rows.length||0}}</span>
      <span class="muted" v-if="sample?.day">{{sample.source}} · {{sample.day}} · 获取于 {{stamp(sample.fetched)}}</span>
    </div>
    <select v-model="sort"><option value="amount">按成交额降序</option><option value="pct">按涨幅降序</option><option value="turnover">按换手率降序</option></select></div>
    <p v-if="sample?.requested" class="muted">日线参考 {{ sample.reference||'仅自选' }} · 请求 {{sample.requested}} 只，实际返回 {{sample.rows.length}} 只可用样本。</p>
    <div v-if="!sample?.rows.length" class="empty"><ScanSearch :size="32"/>
      <h3>{{busy?'正在读取数据，请稍候':type==='screen'?'先同步最近一个已发布的交易日':'用最新行情重新核对候选股'}}</h3>
      <p>{{busy?'可先浏览其他页面，数据就绪后会保存在本机。':'点击右上角更新。筛选只基于实际返回的数据，结果不代表上涨概率。'}}</p>
    </div>
    <div class="empty" v-else-if="!screened.length">暂无匹配项，可放宽筛选条件。</div>
    <template v-else>
      <table><thead><tr><th>证券</th><th>代码</th><th>价格</th><th>涨跌幅</th><th>成交额</th><th>换手率</th><th>高 / 低</th><th></th></tr></thead>
        <tbody><tr v-for="r in screened.slice((page-1)*30,page*30)" :key="r.code" @click="$emit('inspect',r.code)">
          <td><b>{{r.name}}</b><small v-if="type==='liquid'">{{r.source}} {{stamp(r.time)}}</small></td><td class="muted">{{r.code}}</td><td>{{ price(r.price) }}</td>
          <td :class="tone(r.pct)">{{ pct(r.pct) }}</td><td>{{ amount(r.amount) }}</td>
          <td>{{ fmt(r.turnover) }}%</td><td>{{fmt(r.high)}} / {{fmt(r.low)}}</td><td><ArrowRight :size="15"/></td>
        </tr></tbody>
      </table>
      <div class="row paginate"><button :disabled="page<=1" @click="page--"><ChevronLeft :size="16"/></button>
        {{ page }} / {{Math.ceil(screened.length/30)}}<button :disabled="page*30>=screened.length" @click="page++"><ChevronRight :size="16"/></button></div>
    </template>
  </article>
</template>
