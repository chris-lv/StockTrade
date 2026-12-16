<script setup lang="ts">
import {computed,onMounted,ref,watch} from 'vue'
import {ArrowRight,ChartNoAxesCombined,ChevronLeft,ChevronRight,Search,X} from 'lucide-vue-next'
import {amount,fmt,pct,ratio,send,signed,state,tone,working} from './core'
import {publicResearch as result} from './lab'

defineEmits<{inspect:[code:string],backtest:[code:string]}>()
const data=computed(()=>result.value&&'rows' in result.value?result.value:null)
const byIndustry=ref(false),industry=ref(''),needle=ref(''),focus=ref('')
const table=ref<HTMLDivElement>(),page=ref(1),size=20
const query=computed(()=>needle.value.trim().toLowerCase())
// 先在完整榜单里筛选，再分页。保留后台计算的名次与行业样本口径。
const stocks=computed(()=>data.value?.rows.filter(r=>(!industry.value||r.industry===industry.value)
  &&[r.name,r.code,r.industry].some(s=>s.toLowerCase().includes(query.value)))||[])
const groups=computed(()=>data.value?.industries.filter(g=>g.name.toLowerCase().includes(query.value))||[])
const count=computed(()=>byIndustry.value?groups.value.length:stocks.value.length)
const start=computed(()=>(page.value-1)*size)
const stockPage=computed(()=>stocks.value.slice(start.value,start.value+size))
const groupPage=computed(()=>groups.value.slice(start.value,start.value+size))
const stock=computed(()=>byIndustry.value?null:stockPage.value.find(r=>r.code===focus.value)||stockPage.value[0])
const group=computed(()=>byIndustry.value?groupPage.value.find(g=>g.name===focus.value)||groupPage.value[0]:null)
const members=computed(()=>data.value?.rows.filter(r=>r.industry===group.value?.name).length||0)
const rules:Record<string,string>={
  行业强度:'行业等权涨跌幅与上涨家数占比',价格形态:'收盘在日内区间的位置与涨跌幅',
  交易活跃:'成交额和换手率',相对估值:'市盈率与同行有效市盈率中位数的比较'
}
function change(current:number|null,before:number|null){
  // 缺失项不按零分解释，贡献的增减也可能来自权重重新分配。
  if(current==null)return before==null?'—':'缺失'
  return before==null?'新增':signed(current-before)
}
function switchList(groups:boolean,filter=''){
  byIndustry.value=groups
  industry.value=filter
  needle.value=''
}
// 同日补齐上期时保留用户正在查看的股票和滚动位置。
watch([()=>data.value?.day,query,industry,byIndustry],()=>{page.value=1;focus.value=''})
watch(count,n=>{if(start.value>=n)page.value=1})
watch([start,query,industry,byIndustry],()=>table.value?.scrollTo(0,0))
onMounted(()=>send('publicResearch'))
</script>

<template>
  <section v-if="!data" class="panel empty lift">
    <ChartNoAxesCombined :size="30"/>
    <h2>{{working('bao')?'正在同步日线池':result?'公开样本暂不可用':'正在计算公开评分…'}}</h2>
    <p v-if="result&&'error' in result">{{result.message}}</p>
    <p>使用 BaoStock 盘后日线，在同一个交易日比较候选和行业。评分不使用个人账户或自选信息。</p>
    <button v-if="result" class="primary" :disabled="working('bao')" @click="send('syncPublic')">获取日线</button>
  </section>
  <template v-else>
    <div v-if="data.stale||data.day!==state?.poolTarget" class="tip warn">
      样本截至 {{data.day}}，{{state?.poolTarget?'最近收盘日为 '+state.poolTarget:'交易日历待确认'}}。以下结果仅供回看。
    </div>
    <section class="lab-hero snapshot lift">
      <div><small>{{data.source}}　/　{{data.day}} 收盘</small><h2>公开样本比较</h2>
        <p>固定权重 · 不使用自选、持仓或资金</p></div>
      <div><small>日线样本</small><strong>{{fmt(data.universe,0)}}</strong></div>
      <div><small>候选股票</small><strong>{{fmt(data.count,0)}}</strong></div>
      <div><small>可比行业</small><strong>{{data.industries.length}}</strong></div>
      <div><small>上涨占比</small><strong>{{ratio(data.breadth)}}</strong></div>
    </section>
    <div class="research-grid public-grid lift">
      <section class="panel stack tight">
        <div class="between wrap">
          <div class="segment">
            <button :class="{active:!byIndustry}" @click="switchList(false)">候选榜</button>
            <button :class="{active:byIndustry}" @click="switchList(true)">行业榜</button>
          </div>
          <div class="search"><Search :size="15"/>
            <input type="search" v-model="needle" :placeholder="byIndustry?'搜索行业':'代码、名称或行业'" aria-label="筛选公开样本"/>
          </div>
        </div>
        <div v-if="industry" class="row wrap">
          <button class="badge" @click="industry=''" aria-label="清除行业筛选">{{industry}} <X :size="13"/></button>
          <span class="muted small">保留全榜名次</span>
        </div>
        <p v-else-if="byIndustry">按等权日涨跌幅排序，至少 10 只样本。行业包含非主板股票。</p>
        <p v-else>沪深主板 · 非 ST · 成交额 ≥ 1 亿 · 日内有波动</p>
        <div ref="table" class="lab-scroll">
          <div v-if="!count" class="empty">
            <template v-if="industry||query">
              没有匹配的{{byIndustry?'行业':'候选'}}
              <button class="soft" @click="switchList(byIndustry)">清空筛选</button>
            </template>
            <template v-else>{{byIndustry?'缺少有效分类或足量同行样本，可返回候选榜查看量价评分。':'当前日线中没有通过初筛的股票。'}}</template>
          </div>
          <table v-else-if="byIndustry" class="ranking">
            <thead><tr><th>排名</th><th>行业</th><th>等权涨跌</th><th>上涨 / 样本</th><th>成交额</th></tr></thead>
            <tbody><tr v-for="g in groupPage" :key="g.name" :class="{picked:g===group}" @click="focus=g.name">
              <td>{{g.rank}}</td><td><button @click="focus=g.name" :aria-pressed="g===group"><b>{{g.name}}</b></button></td>
              <td :class="tone(g.pct)">{{pct(g.pct)}}</td><td>{{g.up}} / {{g.count}}</td><td>{{amount(g.amount_yuan)}}</td>
            </tr></tbody>
          </table>
          <table v-else class="ranking">
            <thead><tr><th>排名</th><th>股票</th><th>评分</th><th>涨跌幅</th><th>覆盖率</th></tr></thead>
            <tbody><tr v-for="r in stockPage" :key="r.code" :class="{picked:r===stock}" @click="focus=r.code">
              <td>{{r.rank}}</td><td><button @click="focus=r.code" :aria-pressed="r===stock"><b>{{r.name}}</b></button><small>{{r.code}}</small></td>
              <td><b class="score">{{fmt(r.score,2)}}</b></td><td :class="tone(r.pct)">{{pct(r.pct)}}</td><td>{{r.coverage}}%</td>
            </tr></tbody>
          </table>
        </div>
        <div class="between muted small" v-if="count">
          <span>共 {{fmt(count,0)}} {{byIndustry?'个行业':'只股票'}}</span>
          <div class="row" v-if="count>size">
            <button class="icon" :disabled="page===1" aria-label="上一页" @click="page--"><ChevronLeft :size="15"/></button>
            {{page}} / {{Math.ceil(count/size)}}
            <button class="icon" :disabled="page*size>=count" aria-label="下一页" @click="page++"><ChevronRight :size="15"/></button>
          </div>
        </div>
      </section>
      <section v-if="stock" :key="stock.code" class="panel stack tight lift">
        <div class="between">
          <div><h2>{{stock.name}} <small class="muted">{{stock.code}}</small></h2>
            <p>{{stock.industry||'暂无分类'}} · 覆盖 {{stock.coverage}}%</p></div>
          <strong class="dial" :style="{'--arc':stock.score*3.6+'deg'}">{{fmt(stock.score)}}</strong>
        </div>
        <div>
          <p v-if="stock.previous">较 {{data.previous_day}}　评分 {{signed(stock.score-stock.previous.score)}} · 原排名 {{stock.previous.rank}} · 原覆盖 {{stock.previous.coverage}}%</p>
          <p v-else>{{data.previous_day?data.previous_day+' 未入选，暂无评分变化。':'点击「补齐上期」联网获取前一个交易日的数据，约需 1 至 3 分钟。'}}</p>
          <p v-if="stock.previous&&stock.previous.industry!==stock.industry">原分类为{{stock.previous.industry||'未分类'}}，行业口径有变化。</p>
        </div>
        <table class="parts">
          <thead><tr><th>因子</th><th>分值</th><th>有效权重</th><th>贡献</th><th>贡献变化</th></tr></thead>
          <tbody v-for="(weight,k) in data.weights" :key="k">
            <tr :title="rules[k]+' · 固定权重 '+weight+'%'">
              <td>{{k}}<i v-if="stock.parts[k]!=null"><i :style="{width:stock.parts[k]+'%'}"/></i></td>
              <td>{{fmt(stock.parts[k],1)}}</td>
              <td>{{stock.parts[k]==null?'—':fmt(100*weight/stock.coverage,1)+'%'}}</td>
              <td><b>{{fmt(stock.contributions[k])}}</b></td>
              <td>{{stock.previous?change(stock.contributions[k],stock.previous.contributions[k]):'—'}}</td>
            </tr>
            <tr v-if="stock.missing[k]"><td colspan="5" class="reason">{{stock.missing[k]}}</td></tr>
          </tbody>
        </table>
        <p>收盘 {{fmt(stock.price_yuan)}} 元 · 成交 {{amount(stock.amount_yuan)}} · 换手 {{ratio(stock.turnover)}}<br>
          市盈率 {{fmt(stock.pe)}} · 同行中位数 {{fmt(stock.median_pe)}}</p>
        <div class="row">
          <button class="soft" @click="$emit('inspect',stock.code)">查看行情</button>
          <button class="primary" @click="$emit('backtest',stock.code)">策略回测 <ArrowRight :size="14"/></button>
        </div>
      </section>
      <section v-else-if="group" :key="group.name" class="panel stack tight lift">
        <div class="between wrap">
          <h2>{{group.name}}</h2><strong class="big" :class="tone(group.pct)">{{pct(group.pct)}}</strong>
        </div>
        <p v-if="group.previous">{{data.previous_day}} · 第 {{group.previous.rank}} 名 · 等权 {{pct(group.previous.pct)}} · {{group.previous.count}} 只</p>
        <p v-else>{{data.previous_day?data.previous_day+' 无同口径可比数据。':'可联网补齐上期，约需 1 至 3 分钟。'}}</p>
        <div class="lab-numbers">
          <div><small>上涨占比</small><b>{{ratio(100*group.up/group.count)}}</b></div>
          <div><small>成交额</small><b>{{amount(group.amount_yuan)}}</b></div>
          <div><small>市盈率中位数</small><b>{{fmt(group.median_pe)}}</b></div>
        </div>
        <div>
          <h3>行业领涨股</h3>
          <button class="listrow between" v-for="item in group.leaders" :key="item.code" @click="$emit('inspect',item.code)">
            <span>{{item.name}} <small class="muted">{{item.code}}</small></span>
            <span class="row" :class="tone(item.pct)">{{pct(item.pct)}}<ArrowRight :size="14"/></span>
          </button>
        </div>
        <button class="primary" :disabled="!members" @click="switchList(false,group.name)">
          {{members?'查看本行业 '+members+' 只候选':'本行业暂无符合条件的候选'}}<ArrowRight v-if="members" :size="15"/>
        </button>
      </section>
    </div>
    <div class="method">
      <p>行业分类 {{data.standard||'待确认'}} · {{data.industry_day||'日期待确认'}} · 已分类 {{fmt(data.classified,0)}} / {{fmt(data.universe,0)}} 只</p>
      <details>
        <summary>公开评分规则 · v{{data.rule_version}}</summary>
        <p v-for="(weight,k) in data.weights" :key="k">{{k}} {{weight}}%　{{rules[k]}}</p>
        <p>行业至少 10 只。市盈率取大于 0 且小于 1000 的样本，至少 5 只才计算中位数。</p>
        <p>覆盖率为可用因子的固定权重之和。有效权重按可用项重新折算，贡献为分值乘以有效权重。贡献变化对比上次不同样本日，可能受缺项影响。</p>
        <p>覆盖率至少 60% 的候选优先，同组按评分从高到低排序，同分时依次看成交额和代码。评分仅用于样本比较，不能代表上涨概率。</p>
      </details>
    </div>
  </template>
</template>

<style scoped>
.public-grid{grid-template-columns:minmax(0,1.2fr) minmax(360px,1fr)}
.snapshot{padding-block:15px}
.snapshot h2{font-size:19px}
.lab-scroll{max-height:clamp(225px,100vh - 477px,470px)}
.ranking td:nth-child(2){white-space:normal;overflow-wrap:anywhere}
.ranking button{text-align:left}
.public-grid h2,.public-grid .badge{white-space:normal;overflow-wrap:anywhere;text-align:left}
.dial{flex:none}
.parts td,.parts th{padding:8px 4px;cursor:default}
.parts tbody+tbody{border-top:1px solid #edf1f4}
.parts tbody tr+tr{border:0}
.parts tr:hover{background:transparent}
.parts i{display:block;height:3px;background:#e5eeee;border-radius:3px;margin-top:4px}
.parts i i{background:#18a583;transform-origin:left;animation:grow .38s ease-out}
.parts td.reason{padding-top:0;white-space:normal;font-size:12px;color:#955722}
.method{font-size:13px;color:var(--muted)}
.method summary{cursor:pointer;color:var(--teal);margin-block:6px}
@media(max-width:1170px){
  .public-grid{gap:12px}
  .search{width:175px}
  .parts td,.parts th{font-size:12px}
}
</style>
