<script setup lang="ts">
import {computed,onMounted,ref,watch} from 'vue'
import {RefreshCw,ArrowRight,FlaskConical,Wallet,Play,History} from 'lucide-vue-next'
import {state as st,send,working,money,pct,price,ratio,tone,stamp,signed,signedMoney} from './core'
import {review,paper,backtest as result,backtestIssue,type Sample} from './lab'
import LinePlot from './LinePlot.vue'
const props=defineProps<{initial:string}>()
const emit=defineEmits<{navigate:[id:string,code?:string]}>()
const tabs=['效果追踪','模拟交易','策略回测','AI 留档']
const tab=ref(props.initial?2:0),source=ref(''),selected=ref<Sample>(),view=ref('')
const initial=ref('100000'),form=ref({side:'buy',code:'',price:'',qty:100})
const options=ref({code:props.initial||result.value?.args.code||'',kind:'ma',fast:5,slow:20,slip:5,period:120,initial:'100000'})
const items=computed(()=>review.value?.items||[])
const sources=computed(()=>[...new Set(items.value.map(x=>x.source))])
const rows=computed(()=>items.value.filter(x=>(!source.value||source.value===x.source)&&(!view.value||view.value===x.view)))
const summary=computed(()=>{
  const eligible=rows.value.filter(x=>x.eligible)
  function measure(n:1|5){
    const ready=eligible.filter(x=>x.outcome?.[n===1?'r1':'r5']!=null)
    const wins=ready.filter(x=>x.outcome?.[n===1?'win1':'win5']).length
    return {n,wins,count:ready.length,rate:ready.length?100*wins/ready.length:null}
  }
  return {total:eligible.length,rates:[measure(1),measure(5)]}
})
const last=computed(()=>result.value?.curve.at(-1))
const comparison=computed(()=>result.value?.comparison)
const strategyNames={ma:'双均线',breakout:'区间突破',hold:'买入持有'}
function runTest(){
  if(working('backtest'))return
  // 新请求被日线校验拦截时，不保留上一次的收益曲线。
  result.value=undefined
  backtestIssue.value=''
  send('backtest',options.value)
}
const isStock=(c:string)=>/^(60[0135]\d{3}\.SH|00[0123]\d{3}\.SZ)$/.test(c)
const test=(code:string)=>{options.value.code=code;tab.value=2}
const simulate=(code:string)=>{form.value.code=code;form.value.price='';tab.value=1}
const stockHold=computed(()=>paper.value?.positions.find(p=>p.code.startsWith(form.value.code.trim())&&form.value.code.trim().length>=6))
watch([source,view,items],()=>selected.value=undefined)
watch(tab,i=>{
  if(i===0||i===1||i===3)send('review')
  document.querySelector('main')?.scrollTo(0,0)
})
watch(()=>paper.value?.revision,(v,old)=>{if(old!=null&&old!==v)form.value.price=''})
onMounted(()=>send('review'))
</script>
<template>
 <div class="between wrap">
   <div class="tabs"><button v-for="(t,i) in tabs" :key="t" :class="{active:tab===i}" @click="tab=i">{{t}}</button></div>
   <button v-if="tab===0" class="secondary" :disabled="working('review')" @click="send('review',{refresh:true})"><RefreshCw :size="15" :class="{spin:working('review')}"/>{{working('review')?'核对中…':'更新追踪日线'}}</button>
   <button v-if="tab===1&&paper?.positions.length" class="secondary" :disabled="working('paper')" @click="send('paperQuotes')"><RefreshCw :size="15" :class="{spin:working('paper')}"/>刷新模拟估值</button>
   <span v-if="tab===2" class="badge">已收盘日线 · 仅作历史验证</span>
 </div>
 <div class="lab-loading" v-if="working('review')||working('backtest')||working('paper')"></div>
 <template v-if="tab===0">
   <div class="lab-hero">
     <div><small>方向验证　/　{{review?.day||'日历待核对'}}</small><h2>{{summary.total}} 条有效判断</h2><p>{{rows.length-summary.total}} 条未触发、观望或重复</p></div>
     <div v-for="m in summary.rates" :key="m.n"><small>{{m.n}} 日命中率</small><strong>{{ratio(m.rate)}}</strong><p>命中 {{m.wins}} / 到期 {{m.count}}</p></div>
     <button class="secondary" @click="emit('navigate','research')">研究候选<ArrowRight :size="15"/></button>
   </div>
   <section class="panel stack tight lift">
     <div class="between wrap"><h2>建议与触发记录</h2>
       <div class="row wrap">
         <select v-model="source" aria-label="来源" class="sources"><option value="">全部来源</option><option v-for="s in sources" :key="s">{{s}}</option></select>
         <select v-model="view" aria-label="方向"><option value="">全部方向</option><option v-for="d in ['看多','看空','观望','观察']" :key="d">{{d}}</option></select>
       </div>
     </div>
     <p>最近 60 份操作计划和 60 份 AI 研究。只统计已触发的本地买入信号和明确的模型方向，同来源同股同日取首次。次交易日开盘到第 1 / 5 日收盘，涨跌按标的原方向展示，看空遇跌计命中，持平计未中。未计费用，样本少时请谨慎解读。</p>
     <div class="lab-scroll" v-if="rows.length">
       <table><thead><tr><th>标的 / 生成</th><th>来源</th><th>信号</th><th>1 日涨跌</th><th>5 日涨跌</th><th>5 日结果</th></tr></thead>
       <tbody><tr v-for="r in rows" :key="r.id" @click="selected=r" :class="{picked:selected===r}">
         <td><button @click="selected=r"><b>{{r.name}}</b></button><small>{{stamp(r.created)}}</small></td>
         <td><div class="elide" :title="r.source">{{r.source}}</div><small>{{r.title}}</small></td>
         <td>{{r.view}}<small>{{r.status}}</small></td>
         <td :class="tone(r.outcome?.r1)">{{pct(r.outcome?.r1)}}</td><td :class="tone(r.outcome?.r5)">{{pct(r.outcome?.r5)}}</td>
         <td>{{r.outcome?.win5!=null?(r.outcome.win5?'命中':'未命中'):r.outcome?.note||'不计入'}}</td>
       </tr></tbody></table>
     </div>
     <div class="empty" v-else><History :size="28"/><h3>暂无匹配的观察记录</h3><p>生成有操作计划的简报或在智能研究中完成模型比较后，可在这里追踪。</p></div>
     <div v-if="selected" class="lab-copy lift">
       <div class="between wrap"><b>{{selected.code}} · {{selected.source}}</b><div class="row" v-if="isStock(selected.code)">
         <button class="text" @click="simulate(selected.code)">模拟记账</button><button class="text" @click="test(selected.code)">历史回测</button></div></div>
       <p>{{selected.reason}}</p>
       <p v-if="selected.outcome?.source">追踪日线 · {{selected.outcome.source}}</p>
       <p v-if="selected.side!=='ai'">{{selected.window}}　{{selected.low?'区间 '+price(selected.low)+'–'+price(selected.high):''}}　止损 {{price(selected.stop)}}　止盈 {{price(selected.gain)}}　参考数量 {{selected.qty}}</p>
       <p>记录价 {{price(selected.price)}}　{{selected.when?'判断或提醒 '+stamp(selected.when):'未记录到提醒'}}　{{selected.outcome?.day?'基准 '+selected.outcome.day+' 开盘 '+selected.outcome.base+' 元 · '+selected.outcome.mode:''}}　{{selected.outcome?.adverse!=null?'5 日最低相对开盘 '+pct(selected.outcome.adverse):''}}</p>
     </div>
   </section>
 </template>
 <template v-if="tab===1">
   <div class="tip"><Wallet :size="16"/>独立的虚拟账户。手动记入假设成交，不校验市场能否成交，不改变真实自选、持仓和资金。</div>
   <form v-if="!paper" class="panel stack" @submit.prevent="send('paper',{side:'start',initial})">
     <h2>开通本机模拟账户</h2><p>自行设置初始资金，首次确认后保留完整交易记录。</p>
     <div class="row fields"><label>模拟本金（元）<input name="virtual-capital" v-model="initial" inputmode="decimal" required/></label>
       <button class="primary" type="submit">创建模拟账户</button></div>
   </form>
   <template v-else>
     <div class="lab-hero"><div><small>模拟总资产 · 元</small><strong>{{money(paper.assets)}}</strong><p>本金 {{money(paper.initial)}}</p></div>
       <div><small>可用现金</small><strong>{{money(paper.cash)}}</strong></div><div><small>已实现盈亏</small><strong>{{signedMoney(paper.realized)}}</strong></div></div>
     <form class="panel stack tight" @submit.prevent="send('paper',{...form,revision:paper.revision})">
       <div class="between wrap"><h2>模拟成交</h2><p>沪深主板，整百股，按本机日期隔日解锁。佣金按操作计划，另计示例税费。</p></div>
       <div class="row fields">
         <label>方向<select v-model="form.side" name="paper-side"><option value="buy">模拟买入</option><option value="sell">模拟卖出</option></select></label>
         <label>证券代码<input v-model.trim="form.code" name="paper-code" required placeholder="六位代码"/></label>
         <label>价格（元）<input v-model.trim="form.price" name="paper-price" inputmode="decimal" required placeholder="假设成交价"/></label>
         <label>股数<input type="number" v-model.number="form.qty" min="100" max="1000000" step="100" required/></label>
         <button type="submit" class="primary">记录模拟成交</button>
       </div>
       <p v-if="stockHold">已持有 {{stockHold.qty}} 股　可卖 {{stockHold.free}} 股</p>
     </form>
     <section class="panel stack tight" v-if="paper.positions.length">
       <div class="between"><h2>模拟持仓</h2><p>按手动刷新的快照估值，缺少报价时不汇总资产。</p></div>
       <div class="lab-scroll"><table><thead><tr><th>证券</th><th>持有 / 可卖</th><th>总成本</th><th>估计市值</th><th>浮盈亏</th><th>报价时间</th></tr></thead>
         <tbody><tr v-for="p in paper.positions" :key="p.code" @click="form.code=p.code;form.side='sell';form.price=''">
           <td>{{p.code}}</td><td>{{p.qty}} / {{p.free}}</td><td>{{money(p.cost)}}</td><td>{{money(p.value)}}</td>
           <td>{{signedMoney(p.value!=null?p.value-p.cost:null)}}</td><td>{{stamp(p.quote)}}<small>{{p.source}}</small></td>
         </tr></tbody>
       </table></div>
     </section>
     <section class="panel stack tight"><h2>模拟流水 <small class="muted">最近 60 条</small></h2>
       <div class="lab-scroll" v-if="paper.history.length"><table><thead><tr><th>记账时间</th><th>证券</th><th>方向</th><th>价格 × 数量</th><th>费用</th><th>现金变动</th><th>实现盈亏</th></tr></thead>
       <tbody><tr v-for="(r,i) in paper.history" :key="i">
         <td>{{stamp(r.created)}}</td><td>{{r.code}}</td><td>{{r.side==='buy'?'买入':'卖出'}}</td><td>{{money(r.price)}} × {{r.qty}}</td>
         <td>{{money(r.fees)}}</td><td>{{signedMoney(r.net)}}</td><td>{{signedMoney(r.realized)}}</td></tr></tbody></table></div>
       <p v-else>首次模拟买入后显示费用和可用现金变化。</p>
     </section>
   </template>
 </template>
 <template v-if="tab===2">
   <form class="panel stack lift" @submit.prevent="runTest">
     <div class="between wrap"><h2 class="row"><FlaskConical :size="18"/>单股策略实验</h2>
       <div class="segment"><button type="button" :class="{active:options.kind==='ma'}" @click="options.kind='ma'">双均线</button>
       <button type="button" :class="{active:options.kind==='breakout'}" @click="options.kind='breakout'">区间突破</button></div></div>
     <div class="row fields">
       <label>沪深主板代码<input name="test-code" required v-model.trim="options.code" placeholder="六位代码"/></label>
       <label>本金（元）<input v-model="options.initial" required inputmode="decimal"/></label>
       <label>回测日数<input v-model.number="options.period" type="number" min="20" max="160" required/></label>
       <label>短窗口<input type="number" min="2" max="40" v-model.number="options.fast" required/></label>
       <label>长窗口<input type="number" min="5" max="100" v-model.number="options.slow" required/></label>
       <label>滑点（万分之）<input type="number" min="0" max="100" v-model.number="options.slip" required/></label>
     </div>
     <div class="between wrap"><p>{{options.kind==='ma'?'短期均价高于长期均价时持有，否则空仓。':'收盘突破此前长窗口最高价买入，跌破此前短窗口最低价卖出。'}}<br>收盘判断，次日开盘模拟成交。滑点模拟成交价向不利方向偏移。</p>
       <button type="submit" class="primary" :disabled="working('backtest')"><Play :size="15"/>{{working('backtest')?'回测中…':'运行回测'}}</button></div>
     <p>同时对照双均线、区间突破和买入持有，所选策略另显示收益曲线与成交明细。</p>
   </form>
   <div class="tip warn" v-if="backtestIssue" role="alert">回测未运行 · {{backtestIssue}}</div>
   <template v-if="result&&last">
     <div class="tip warn" v-if="result.cached||last.day!==st?.poolTarget">使用{{result.cached?'本地缓存':'可用日线'}}，截止日 {{last.day}}。</div>
     <section class="panel stack lift">
       <div class="between wrap"><h2>{{result.args.code}} · {{result.args.kind==='ma'?'双均线':'区间突破'}} {{result.args.fast}} / {{result.args.slow}}</h2>
       <p>{{result.source}} · {{result.curve[0].day}} 至 {{last.day}} · {{result.curve.length}} 根 {{result.mode}} 日线</p></div>
       <p>交易日连续性已核对，包含计算首个信号所需的前 {{result.warmup}} 个交易日。</p>
       <div class="lab-numbers">
         <div><small>策略收益</small><strong :class="tone(last.value)">{{pct(last.value)}}</strong></div>
         <div><small>持有涨跌</small><strong :class="tone(last.base)">{{pct(last.base)}}</strong></div>
         <div><small>最大回撤</small><strong>{{ratio(result.drawdown)}}</strong></div>
         <div><small>盈利 / 平仓</small><strong>{{result.wins}} / {{result.exits}}</strong></div>
         <div><small>累计费用（元）</small><strong>{{money(result.fees)}}</strong></div>
       </div>
       <LinePlot :values="result.curve.map(x=>x.value)" :base="result.curve.map(x=>x.base)" :days="result.curve.map(x=>x.day)" label="策略与持有涨跌对比"/>
       <div class="between wrap small"><span>{{result.curve[0].day}}</span><div class="row"><b style="color:var(--strategy-line)">━ 策略</b><span style="color:var(--benchmark-line)">━ 持有（不计成本）</span></div><span>{{last.day}}</span></div>
       <p>本金 {{money(result.args.initial)}} 元 · 双向滑点各万分之 {{result.args.slip}} · 佣金万分之 {{result.commission}}，最低 {{result.minimum}} 元 · 高开 ≥ 9.8% 暂缓买入，低开 ≥ 9.8% 暂缓卖出，跳过 {{result.skipped}} 次。期末 {{result.size}} 股按收盘估值，未强制平仓。回撤按每日收盘权益距此前最高值的降幅计算。</p>
     </section>
     <section v-if="comparison" class="panel stack tight lift">
       <div class="between wrap"><h2>策略对照 · {{result.args.code}}</h2>
         <span v-if="'count' in comparison" class="badge">{{comparison.start}} 至 {{comparison.end}} · 共同样本 {{comparison.count}} 日</span>
       </div>
       <p v-if="'issue' in comparison" class="tip warn" role="status">暂无对照 · {{comparison.issue}}</p>
       <template v-else>
         <p v-if="comparison.count!==result.curve.length" class="tip warn">突破信号需要更长的预热期。下表从共同起点以相同本金重新回测，区间比上图短。</p>
         <div class="lab-scroll"><table aria-label="同区间策略对照">
           <thead><tr><th>策略</th><th>区间收益</th><th>超额（百分点）</th><th>最大回撤</th><th>费用（元）</th><th>成交笔数</th><th>盈利 / 平仓</th></tr></thead>
           <tbody><tr v-for="r in comparison.rows" :key="r.kind" :class="{picked:r.kind===result.args.kind}">
             <td><b>{{strategyNames[r.kind]}}</b></td><td :class="tone(r.value)">{{pct(r.value)}}</td>
             <td :class="tone(r.excess)">{{signed(r.excess)}}</td><td>{{ratio(r.drawdown)}}</td>
             <td>{{money(r.fees)}}</td><td>{{r.trades??'—'}}</td><td>{{r.exits==null?'—':r.wins+' / '+r.exits}}</td>
           </tr></tbody>
         </table></div>
         <p>两种策略共用 {{result.args.fast}} / {{result.args.slow}} 日窗口、本金、滑点与费率。超额是策略收益率减去持有涨跌幅。持有按首日开盘至末日收盘计算，不计费用、滑点和整手限制。</p>
       </template>
     </section>
     <section class="panel stack tight"><h2>模拟成交明细</h2>
       <div class="lab-scroll" v-if="result.trades.length"><table><thead><tr><th>信号日</th><th>成交日</th><th>方向</th><th>成交价</th><th>股数</th><th>费用</th><th>单轮盈亏</th></tr></thead>
       <tbody><tr v-for="r in result.trades" :key="r.day"><td>{{r.signal}}</td><td>{{r.day}}</td><td>{{r.side==='buy'?'买入':'卖出'}}</td>
         <td>{{price(r.price)}}</td><td>{{r.qty}}</td><td>{{money(r.fees)}}</td><td>{{signedMoney(r.profit)}}</td></tr></tbody></table></div>
       <p v-else>本区间无成交，请核对信号条件和整手资金。</p>
     </section>
   </template>
   <div class="tip">仅使用单一来源的已收盘日线。剔除预热期后按可用长度计算，交易日缺失时暂停回测。每次用可用现金整手买入或全部卖出。未模拟排队及真实分红到账，历史结果不代表未来表现。</div>
 </template>
 <template v-if="tab===3">
   <section class="panel empty" v-if="!review?.history.length"><History :size="30"/><h2>暂无 AI 研究记录</h2><p>这里保留最近 60 次选股比较与个股诊断。一般简报在「研究简报」查看。</p></section>
   <section class="panel stack tight" v-for="a in review?.history" :key="a.id">
     <div class="between wrap"><h2>{{a.title}} · {{a.source}}</h2><p>{{stamp(a.created)}} · 行情 {{a.day}}</p></div>
     <p>{{a.codes.join(' / ')}}　{{a.question}}</p>
     <div class="lab-copy" v-if="a.text">未计入统计 · {{a.text}}</div>
     <div class="lab-copy" v-for="v in a.items" :key="v.code">
       <div class="between"><b>{{v.name}} · {{v.view}} · {{v.score}} 分</b><button class="text" @click="emit('navigate','research',v.code)">重新诊断</button></div>
       <p>{{v.reason}}</p>
     </div>
   </section>
 </template>
</template>
