<script setup lang="ts">
import {computed,onMounted,ref,watch} from 'vue'
import {ArrowUpRight,RefreshCw,SlidersHorizontal,Sparkles,Microscope,Search,ChartNoAxesCombined,ArrowRight} from 'lucide-vue-next'
import {state as st,send,working,fmt,money,pct,price,amount,tone,stamp,toast} from './core'
import {rank,publicResearch,feeds,diagnosis as detail,analysis,type Ranked} from './lab'
import LinePlot from './LinePlot.vue'
import PublicResearch from './PublicResearch.vue'
const props=defineProps<{initial:string}>()
const emit=defineEmits<{inspect:[code:string],navigate:[id:string,code?:string]}>()
const tabs=['选股评分','行业轮动','财经动态','个股诊断','公开比较']
const tab=ref(props.initial?tabs[3]:tabs[0]),query=ref(props.initial||detail.value?.code||'')
const usesDailyPool=computed(()=>tab.value===tabs[0]||tab.value===tabs[4])
const needle=ref(''),filter=ref(''),news=ref<'news'|'notices'>('news'),sort=ref<'pct'|'amount'|'held'>('pct')
const focus=ref(''),chosen=ref<string[]>([]),mix=ref<Record<string,number>>(),limit=ref(15)
const question=ref(''),busy=computed(()=>working('ai.research'))
const vendor=computed(()=>st.value!.config.provider)
const model=computed(()=>st.value!.config.profiles[vendor.value]?.research||st.value!.config.models[vendor.value])
const groups=computed(()=>[...(rank.value?.industries||[])].sort((a,b)=>b[sort.value]-a[sort.value]))
const rows=computed(()=>rank.value?.rows.filter(r=>[r.name,r.code,r.industry].some(s=>s?.toLowerCase().includes(needle.value.trim().toLowerCase())))||[])
const current=computed(()=>rows.value.find(r=>r.code===focus.value)||rows.value[0])
const stock=computed(()=>rank.value?.selected?.code===detail.value?.code?rank.value?.selected:null)
const bars=computed(()=>detail.value?.bars)
const heading=computed(()=>detail.value?.quote?.name||stock.value?.name||detail.value?.code)
const holding=computed(()=>st.value?.watch.find(r=>r.code===detail.value?.code&&r.shares>0))
const articles=computed(()=>feeds.value?.[news.value]?.rows.filter(x=>(x.title+x.code+x.source).includes(filter.value.trim()))||[])
const names:Record<string,string>={news:'新闻',notices:'公告',rotation:'行业 ETF',bars:'日线',quote:'报价'}
const mainBoard=(code:string)=>/^(60[0135]\d{3}\.SH|00[0123]\d{3}\.SZ)$/.test(code)
const selected=computed(()=>tab.value===tabs[3]?[detail.value?.code]:chosen.value)
const answer=computed(()=>analysis.value&&analysis.value.title===(tab.value===tabs[3]?'个股诊断':'候选比较')
  &&(tab.value!==tabs[3]||analysis.value.codes[0]===detail.value?.code)?analysis.value:null)
const hints:Record<string,string>={'行业强度':'等权涨幅与上涨家数占比','价格形态':'收盘在日内区间的位置与涨幅','交易活跃':'成交额和换手率','相对估值':'市盈率相对同行正值中位数','公告风险':'近 30 天标题风险词，缺失不计','市场广度':'样本上涨家数占比','资金适配':'可用资金能否覆盖一手，不含费用'}
function choose(r:Ranked){
  if(chosen.value.includes(r.code))chosen.value=chosen.value.filter(c=>c!==r.code)
  else if(chosen.value.length===5)toast('每次最多比较 5 只股票')
  else chosen.value.push(r.code)
}
watch(rank,v=>{chosen.value=chosen.value.filter(c=>v?.rows.some(x=>x.code===c&&x.score!=null))})
function jump(i:number){
  tab.value=tabs[i]
  document.querySelector('main')?.scrollTo(0,0)
}
function diagnose(code:string){
  if(!code.trim()||working('diagnose'))return
  query.value=code.trim()
  jump(3)
  send('diagnose',{code:query.value})
}
function ask(){
  send('analyze',{kind:tab.value===tabs[3]?'stock':'compare',code:detail.value?.code,codes:chosen.value,question:question.value})
}
function update(){send('research',{refresh:true})}
onMounted(()=>{
  send('research')
  if(props.initial)diagnose(props.initial)
})
</script>
<template>
<template v-if="st">
  <div class="between wrap">
    <div class="tabs"><button v-for="(t,i) in tabs" :key="t" :class="{active:tab===t}" @click="jump(i)">{{t}}</button></div>
    <div v-if="usesDailyPool" class="row">
      <button v-if="tab===tabs[4]&&publicResearch&&'rows' in publicResearch&&!publicResearch.previous_day" class="soft"
        title="联网获取样本日前一个交易日的日线，约需 1 至 3 分钟" :disabled="working('bao')" @click="send('publicPrevious')">补齐上期</button>
      <button class="secondary" :disabled="working('bao')" @click="tab===tabs[4]?send('syncPublic'):send('sync',{kind:'screen'})">
        <RefreshCw :size="15" :class="{spin:working('bao')}"/>{{working('bao')?'同步日线中…':'同步日线池'}}
      </button>
    </div>
    <button v-else-if="tab!==tabs[3]" class="secondary" :disabled="working('feeds')" @click="update"><RefreshCw :size="15" :class="{spin:working('feeds')}"/>{{working('feeds')?'更新中…':'更新行业与资讯'}}</button>
  </div>
  <div class="lab-loading" v-if="working('diagnose')||working('feeds')||busy||working('bao')" aria-label="正在更新"></div>
  <div v-if="st.syncNote&&usesDailyPool" class="tip warn">{{st.syncNote}}</div>
  <div v-if="rank?.day&&rank.day!==st.poolTarget&&tab!==tabs[2]&&tab!==tabs[4]" class="tip warn">日线池截至 {{rank.day}}，与最近收盘日不一致。请在「选股评分」同步。</div>
  <PublicResearch v-if="tab===tabs[4]" @inspect="emit('inspect',$event)" @backtest="emit('navigate','review',$event)"/>
  <template v-if="tab===tabs[0]&&rank">
    <section class="lab-hero">
      <div><small>本地评分　/　{{rank.day||'等待收盘数据'}}</small><h2>从行业到个股</h2><p>主板 · 非 ST · 成交额 ≥ 1 亿 · 有日内波动</p></div>
      <div><small>日线样本</small><strong>{{fmt(rank.universe,0)}}</strong></div>
      <div><small>通过初筛</small><strong>{{fmt(rank.count,0)}}</strong></div>
      <div><small>上涨占比</small><strong>{{rank.breadth==null?'—':rank.breadth+'%'}}</strong></div>
      <button class="secondary" @click="mix=mix?undefined:{...rank.mix}"><SlidersHorizontal :size="15"/>评分权重</button>
    </section>
    <section v-if="mix" class="panel stack lift">
      <div class="between"><h2>调整权重</h2><p>有效项目按比例折算到 100 分，缺失项不计。</p></div>
      <div class="weights"><label v-for="(_,k) in rank.mix" :key="k" :title="hints[k]">{{k}}<input type="number" min="0" max="100" step="1" v-model.number="mix[k]"/></label></div>
      <div class="between wrap"><p>公告风险来自已诊断标的的标题样本。资金适配只检查一手本金。</p><div class="row"><button class="plain" @click="mix={...rank.defaults}">恢复默认</button><button class="primary" @click="send('weights',mix)">保存并重排</button></div></div>
    </section>
    <section v-if="!rank.day" class="panel empty">
      <ChartNoAxesCombined :size="32"/><h2>同步免费日线，生成候选榜</h2>
      <p>从 BaoStock 获取最近交易日的量价、行业和估值。首次同步可能需要几分钟，可先查看行业轮动或诊断单只股票。</p>
      <div class="row"><button class="primary" :disabled="working('bao')" @click="send('sync',{kind:'screen'})">{{working('bao')?'同步中…':'获取日线'}}</button>
        <button class="soft" @click="jump(3)">个股诊断<ArrowRight :size="15"/></button></div>
    </section>
    <div v-else class="research-grid lift">
      <section class="panel stack tight">
        <div class="between"><h2>候选榜 <small class="muted">{{rows.length}} 只</small></h2><div class="search"><Search :size="15"/><input v-model="needle" placeholder="筛选榜内名称、代码、行业"/></div></div>
        <p>展示前 100 只，覆盖率 ≥ 60% 优先。勾选股票可交给模型比较。</p>
        <div class="lab-scroll"><table class="ranking"><thead><tr><th>选择</th><th>股票</th><th>评分</th><th>涨跌</th><th>覆盖</th></tr></thead>
          <tbody><tr v-for="r in rows.slice(0,limit)" :key="r.code" :class="{picked:r===current}" @click="focus=r.code">
            <td><input type="checkbox" :aria-label="'比较'+r.name" :checked="chosen.includes(r.code)" :disabled="r.score==null" @click.stop="choose(r)"/></td>
            <td><button @click="focus=r.code"><b>{{r.name}}</b></button><small>{{r.code}}</small></td>
            <td><b class="score">{{fmt(r.score,1)}}</b></td><td :class="tone(r.pct)">{{pct(r.pct)}}</td><td>{{r.coverage}}%</td>
          </tr></tbody></table>
          <button class="plain more" v-if="rows.length>limit" @click="limit+=20">查看更多</button>
          <div class="empty" v-if="!rows.length">没有匹配项，可按证券代码直接诊断。</div>
        </div>
      </section>
      <section v-if="current" class="panel stack tight" :key="current.code">
        <div class="between"><div><h2>{{current.name}}</h2><p>{{current.industry||'行业缺失'}}</p></div>
          <strong class="dial" :style="{'--arc':(current.score||0)*3.6+'deg'}">{{fmt(current.score,1)}}</strong></div>
        <div class="meter" v-for="(s,k) in current.parts" :key="k" :title="hints[k]"><span>{{k}} <small>×{{rank.mix[k]}}</small></span><i><i :style="{width:(s||0)+'%'}"/></i><b>{{fmt(s,1)}}</b></div>
        <p>收盘 {{price(current.price)}} 元 · 成交 {{amount(current.amount)}}<br>市盈率 {{fmt(current.pe)}} · 同行业中位数 {{fmt(current.median)}}</p>
        <div class="row wrap"><button class="soft" @click="emit('inspect',current.code)">行情</button>
          <button class="primary" @click="diagnose(current.code)"><Microscope :size="15"/>诊断</button>
          <button class="text" @click="emit('navigate','review',current.code)">回测<ArrowRight :size="14"/></button></div>
      </section>
    </div>
  </template>
  <div class="tip warn" v-if="(tab===tabs[1]||tab===tabs[2])&&feeds?.failed?.length">{{feeds.failed.map(k=>names[k]).join('、')}}更新失败，以下保留最近可用数据。</div>
  <template v-if="tab===tabs[1]">
    <section class="panel stack lift">
      <div class="between wrap"><h2>板块轮动 <small class="muted">{{feeds?.rotation?.day}}</small></h2><p>行业 ETF 样本 · 排名变化对比前一个五日区间</p></div>
      <div class="sectors" v-if="feeds?.rotation">
        <button class="sector" v-for="(r,i) in feeds.rotation.rows" :key="r.code" @click="diagnose(r.code)" :title="(r.source||'腾讯行情')+' · 前五日 '+pct(r.previous)">
          <div class="between"><b>{{i+1}}　{{r.name}}</b><small>{{r.move===0?'持平':r.move>0?'↑ '+r.move:'↓ '+(-r.move)}}</small></div>
          <LinePlot :values="r.series" :label="r.name+'近期走势'" :class="tone(r.twenty)"/>
          <div class="heat"><span v-for="(v,n) in [r.one,r.five,r.twenty]" :key="n" :class="tone(v)" :style="{backgroundColor:'color-mix(in srgb,currentColor '+Math.min(21,5+Math.abs(v)*1.5)+'%,transparent)'}"><small>{{[1,5,20][n]}} 日</small>{{pct(v)}}</span></div>
        </button>
      </div>
      <div v-else class="empty"><p>对比银行、证券、医药、半导体、新能源车和酒类 ETF 的涨跌及排名。</p><button class="primary" :disabled="working('feeds')" @click="update">获取轮动与资讯</button></div>
      <p v-if="feeds?.rotation">同日可用 {{feeds.rotation.rows.length}} / 6 只，按五日涨幅排序。ETF 仅代表样本，点击可查看诊断。</p>
    </section>
    <section class="panel stack" v-if="rank">
      <div class="between wrap"><h2>行业热度 · {{rank.day||'等待日线'}}</h2><div class="segment"><button v-for="k in (['pct','amount','held'] as const)" :key="k" :class="{active:sort===k}" @click="sort=k">{{ {pct:'涨幅',amount:'成交额',held:'持仓市值'}[k]}}</button></div></div>
      <p>分类日期 {{rank.industryDay||'—'}} · 至少 10 只，等权比较。持仓市值只统计当日样本覆盖的本机持股。</p>
      <div class="lab-scroll" v-if="groups.length"><table><thead><tr><th>行业</th><th>涨幅</th><th>上涨 / 样本</th><th>成交额</th><th>持仓市值</th><th>领涨股 · 点击诊断</th></tr></thead><tbody>
        <tr v-for="g in groups" :key="g.standard+g.name"><td :title="g.standard">{{g.name}}</td><td :class="tone(g.pct)">{{pct(g.pct)}}</td><td>{{g.up}} / {{g.count}}</td><td>{{amount(g.amount)}}</td><td>{{money(g.held)}}</td>
          <td><button class="text leader" v-for="r in g.leaders" :key="r.code" @click="diagnose(r.code)" :title="pct(r.pct)">{{r.name}}</button></td></tr>
      </tbody></table></div>
      <button v-else class="secondary" :disabled="working('bao')" @click="send('sync',{kind:'screen'})">同步日线与行业分类</button>
    </section>
  </template>
  <section class="panel stack lift" v-if="tab===tabs[2]">
    <div class="between wrap">
      <div class="segment"><button :class="{active:news==='news'}" @click="news='news'">财经新闻</button><button :class="{active:news==='notices'}" @click="news='notices'">市场公告</button></div>
      <div class="search"><Search :size="15"/><input v-model="filter" placeholder="筛选标题、代码或来源"/></div>
    </div>
    <p>{{news==='news'?'新浪财经滚动资讯':'东方财富市场公告'}} · {{stamp(feeds?.[news]?.time)}} 更新 · 标签只匹配标题关键词，请打开原文核对。</p>
    <div class="headlines">
      <div class="headline" v-for="h in articles" :key="h.title">
        <div><small>{{stamp(h.time)}}</small><p>{{h.source}}</p></div>
        <button :disabled="!h.url" @click="send('article',{url:h.url})">{{h.title}}<ArrowUpRight :size="14" v-if="h.url"/></button>
        <span class="badge" :class="{warn:h.tag==='风险线索'}">{{h.tag}}</span>
        <button v-if="h.code" class="text" @click="diagnose(h.code)">诊断</button>
      </div>
    </div>
    <div class="empty" v-if="!articles.length"><p>{{filter?'未找到匹配标题':'尚无标题，请更新行业与资讯。'}}</p><button v-if="!filter" class="primary" @click="update" :disabled="working('feeds')">获取公开资讯</button></div>
  </section>
  <template v-if="tab===tabs[3]">
    <form class="panel between wrap tight" @submit.prevent="diagnose(query)">
      <div class="row"><div class="search"><Search :size="16"/><input name="diagnose-code" v-model="query" placeholder="输入股票或 ETF 代码" maxlength="10"/></div>
      <button class="primary" :disabled="working('diagnose')||!query.trim()"><Microscope :size="16"/>{{working('diagnose')?'获取中…':'开始诊断'}}</button></div>
      <select v-if="st.watch.length" aria-label="从自选诊断" value="" :disabled="working('diagnose')" @change="diagnose(($event.target as HTMLSelectElement).value)">
        <option value="" disabled>从自选中选择</option><option v-for="w in st.watch" :key="w.code" :value="w.code">{{w.name}}　{{w.code}}</option>
      </select><p v-else>先用免费行情和公告做本地诊断</p>
    </form>
    <div v-if="!detail&&!working('diagnose')" class="panel empty"><Microscope :size="32"/><h2>查看量价、区间和近期公告</h2><p>输入六位代码，或在候选榜和行业轮动中选择标的。</p></div>
    <template v-if="detail">
      <div class="tip warn" v-if="detail.failed.length||bars?.day!==st.poolTarget">{{detail.failed.map(k=>names[k]).join('、')}} 数据未全部更新，请留意各项时间。</div>
      <div class="research-grid lift">
        <section class="panel stack tight">
          <div class="between wrap"><div><h2>{{heading}} <small class="muted">{{detail.code}}</small></h2>
            <p v-if="detail.quote">{{detail.quote.source}} · 报价 {{stamp(detail.quote.time)}} · {{detail.failed.includes('quote')||working('diagnose')?'缓存':'获取时'+(detail.quote.quality||'仅供参考')}}</p></div>
            <div class="row"><button class="secondary" @click="emit('inspect',detail.code)">行情</button><button v-if="mainBoard(detail.code)" class="soft" @click="emit('navigate','review',detail.code)">策略回测</button></div>
          </div>
          <div class="row" v-if="detail.quote"><strong class="big" :class="tone(detail.quote.pct)">{{price(detail.quote.price)}}</strong><span class="change" :class="tone(detail.quote.pct)">{{pct(detail.quote.pct)}}</span></div>
          <template v-if="bars">
            <LinePlot :values="bars.series" class="trend" label="近期收盘走势"/>
            <div class="between wrap"><span class="badge" :class="{warn:bars.issue}">{{bars.issue?'日线待核对':bars.trend}}</span>
              <p>{{bars.source||'腾讯行情'}} · {{detail.failed.includes('bars')||working('diagnose')?'缓存 · ':''}}{{bars.day}} · {{bars.mode}} · 近 {{bars.series.length}} 日</p></div>
            <div class="lab-numbers"><div v-for="(v,i) in bars.ma" :key="i"><small>{{[5,10,20,60][i]}} 日均价</small><b>{{fmt(v,3)}}</b></div></div>
            <p>5 日 {{pct(bars.five)}}　20 日 {{pct(bars.twenty)}}　成交量 / 前 5 日均量 {{fmt(bars.vol)}} 倍</p>
            <div v-if="bars.issue" class="tip warn">{{bars.issue}}。指标仅按现有样本展示。</div>
            <div v-else class="tip">近 20 根日线区间 {{bars.low}} – {{bars.high}} 元。{{bars.trend==='短期偏强'?'关注放量后能否维持在短期均线上方，回落跌破区间低点时重新评估。':'优先观察能否站稳短期均线，若缩量或跌破区间低点，谨慎看待反弹。'}}</div>
          </template>
        </section>
        <section class="panel stack tight">
          <h2>同业与事件</h2>
          <template v-if="stock"><p>{{rank?.day}} · {{stock.industry||'暂无分类'}} · 本地 {{fmt(stock.score,1)}} 分</p>
            <div class="lab-numbers"><div><small>市盈率</small><b>{{fmt(stock.pe)}}</b></div><div><small>同行中位</small><b>{{fmt(stock.median)}}</b></div><div><small>市净率</small><b>{{fmt(stock.pb)}}</b></div></div>
          </template>
          <p v-else>未匹配日线池，估值与行业暂缺。</p>
          <div class="tip" v-if="holding">本机持有 {{holding.shares}}，可卖 {{holding.sellable}}，单位成本 {{price(holding.cost)}}。仅在本机展示。</div>
          <div class="between"><b>公告标题</b><small class="muted">{{stamp(detail.notices?.time)}}</small></div>
          <div class="reports-list" v-if="detail.notices?.rows.length">
            <button v-for="h in detail.notices.rows" :key="h.title" :disabled="!h.url" @click="send('article',{url:h.url})"><small>{{stamp(h.time)}} · {{h.source}} · {{h.tag}}</small>{{h.title}} ↗</button>
          </div>
          <p v-else>暂无公告样本。请另行核对正式披露。</p>
        </section>
      </div>
    </template>
  </template>
  <section class="panel stack tight model-box" v-if="(tab===tabs[0]&&rank?.day)||(tab===tabs[3]&&detail)">
    <div class="between wrap">
      <h2 class="row"><Sparkles :size="18"/>AI {{tab===tabs[0]?'选股比较':'深度诊断'}}</h2>
      <button class="text" @click="emit('navigate','review')">历史与效果追踪 <ArrowRight :size="15"/></button>
    </div>
    <div v-if="tab===tabs[0]" class="row wrap">
      <button class="soft" @click="chosen=rank?.rows.filter(r=>r.score!=null).slice(0,3).map(r=>r.code)||[]">选中榜首 3 只</button>
      <button v-for="c in chosen" :key="c" class="badge" @click="chosen=chosen.filter(v=>v!==c)">{{c}} ×</button>
      <p v-if="!chosen.length">可勾选 1 至 5 只股票，单次请求比较。</p>
    </div>
    <div v-if="vendor==='local'" class="between wrap"><p>已启用本地规则。可在「偏好设置 → AI 服务」选择云端或 Ollama。</p><button class="secondary" @click="emit('navigate','settings','ai')">配置模型</button></div>
    <template v-else>
      <div class="row"><input v-model="question" maxlength="500" placeholder="可选问题，例如近期公告会改变当前判断吗？请勿填写密钥或账户信息。"/>
        <button class="primary" :disabled="busy||!selected.length||(tab===tabs[3]?(working('diagnose')||bars?.day!==st.poolTarget):rank?.day!==st.poolTarget)" @click="ask"><Sparkles :size="15"/>{{busy?'生成中…':'调用 '+st.providers[vendor]}}</button></div>
      <p>{{model}}　仅发送本次选中标的的公开行情、{{tab===tabs[3]?'最近公告标题、':''}}估值与问题，不含本机仓位。每次独立分析，{{vendor==='ollama'?'使用本机服务。':'可能产生费用。'}}</p>
    </template>
    <template v-if="answer">
      <div class="between wrap"><b>最近一次结果 · {{answer.source}}</b><p>{{stamp(answer.created)}}　{{answer.codes.join(' / ')}}</p></div>
      <p v-if="answer.question">{{answer.question}}</p>
      <div v-if="answer.text" class="lab-copy">格式未通过校验，保留原文，不计入统计。{{answer.text}}</div>
      <div class="lab-copy" v-for="a in answer.items" :key="a.code"><b>{{a.name}} · {{a.view}} · {{a.score}} 分</b><p>{{a.reason}}</p></div>
    </template>
  </section>
</template>
</template>
