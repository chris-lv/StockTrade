<script setup lang="ts">
import { computed, ref } from 'vue'
import { Save, KeyRound, CalendarDays, DatabaseBackup, CircleHelp, Check, Clock3 } from 'lucide-vue-next'
import { config as cfg,state as st,send,working } from './core'
const tab=ref('定时简报')
const vendor=computed(()=>cfg.value?.provider||'local')
const tabs=['定时简报','操作计划','AI 服务','行情与数据']
const detail=ref('open')
const active=computed(()=>cfg.value?.slots.find(s=>s.id===detail.value))
const dirty=computed(()=>JSON.stringify(cfg.value)!==JSON.stringify(st.value?.config))
function save(){
  if(cfg.value?.provider==='local')cfg.value.cloudSchedule=false
  send('config',cfg.value)
}
function reset(){
  if(st.value)cfg.value=structuredClone(st.value.config)
}
</script>
<template>
 <template v-if="st && cfg">
  <div class="between">
    <div class="tabs"><button v-for="t in tabs" :key="t" :class="{active:t===tab}" @click="tab=t">{{t}}</button></div>
    <div class="row">
      <button class="plain" v-if="dirty" @click="reset">放弃改动</button>
      <button class="primary" @click="save"><Save :size="15"/>{{dirty?'保存设置':'保存'}}</button>
    </div>
  </div>
  <template v-if="tab==='定时简报'">
    <section class="panel">
      <div class="between fieldrow">
        <div><h2>本机交易日简报</h2><p>需要应用运行且电脑唤醒 · 北京时间 · 每个时段每天最多一份</p></div>
        <input type="checkbox" role="switch" v-model="cfg.schedule" aria-label="总开关"/>
      </div>
      <div class="between fieldrow">
        <div><h3>盘前由 Dot 推送 · 09:15</h3>
          <p>开启时跳过本机盘前定时，仍可手动生成。此开关只控制本机，云端时间、启停及通知需在 Dot 单独管理。</p>
        </div>
        <input type="checkbox" role="switch" v-model="cfg.dotOpen" aria-label="跳过本机盘前"/>
      </div>
      <div class="split-settings">
        <div class="schedule-list">
          <div v-for="s in cfg.slots" :key="s.id" class="row schedule" :class="{chosen:detail===s.id}" @click="detail=s.id">
            <span v-if="s.id==='open'&&cfg.dotOpen" class="badge">Dot</span>
            <input v-else type="checkbox" role="switch" v-model="s.enabled" :aria-label="s.name"/>
            <button class="text" @click="detail=s.id">{{s.name}}</button>
            <span v-if="s.id==='open'&&cfg.dotOpen" style="margin-left:auto">09:15</span>
            <input v-else type="time" v-model="s.time" :aria-label="s.name+'时间'"/>
          </div>
        </div>
        <div class="stack" v-if="active">
          <h3 class="row"><Clock3 :size="16"/>{{active.name}} · 报告要求</h3>
          <label>云端 AI 关注重点<textarea rows="4" maxlength="500" v-model="active.prompt"></textarea></label>
          <label>建议字数（80 – 600 字）<input type="number" min="80" max="600" v-model.number="active.limit"/></label>
          <p class="muted">{{active.id==='open'&&cfg.dotOpen?'这里仅影响本机手动简报，不会修改 Dot 任务。':'本机按持仓和风险参数计算操作计划。'}}自定义要求仅在启用 AI 解读时发送，请勿填写密钥。</p>
        </div>
      </div>
      <div class="between fieldrow">
        <div><h3>开盘后首次补充分析</h3><p>开启本机简报后，09:30–11:30 首次运行时本地复核一次。已有早盘报告或距早盘任务不足 10 分钟时跳过。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.startCheck" aria-label="首次补充分析"/>
      </div>
      <div class="between fieldrow">
        <div><h3>盘后日线补充复盘</h3><p>需启用本机简报和盘后时段。15:01–22:00 每 15 分钟重试缺失的当日日线，已生成的盘后报告缺日线时本机补一份，不追加 AI 费用。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.closeCheck" aria-label="日线补充复盘"/>
      </div>
      <div class="between fieldrow">
        <div><h3>错过后补报</h3><p>启动或唤醒后仅补当天有效窗口内的任务，按实际数据时间生成。</p></div>
        <select v-model.number="cfg.grace"><option v-for="m in [0,5,10,15,30]" :value="m" :key="m">{{m?m+' 分钟内':'仅当分钟'}}</option></select>
      </div>
      <div class="between fieldrow">
        <div><h3>定时报告自动调用 AI</h3><p>{{vendor==='local'?'在「AI 服务」选择并配置模型后可用。':'可能按次计费。调用失败时保留本地摘要，不自动重试。'}}</p></div>
        <input type="checkbox" role="switch" aria-label="定时调用 AI" :disabled="vendor==='local'" v-model="cfg.cloudSchedule"/>
      </div>
    </section>
    <div class="tip"><CalendarDays :size="17"/>已核对的交易日历截至 {{st.calendarEnd}}。周末与休市日跳过，未知年份暂停。{{st.tray?'监控或定时开启后，关窗会收至托盘。':'当前无托盘，关窗会退出。'}}</div>
  </template>
  <template v-if="tab==='操作计划'">
    <section class="panel stack">
      <div class="row"><h2>仓位与风险预算</h2><span class="badge">仅本机测算</span></div>
      <div class="between fieldrow"><div><h3>5 分钟盯盘</h3><p>与交易时段自动刷新共用开关。仅复核最新计划，分钟数据中断或报价延迟时暂停。持仓风险线按快照检查。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.auto" aria-label="5 分钟盯盘"/></div>
      <div class="between fieldrow"><h3>同一标的同类计划提醒间隔</h3>
        <select v-model.number="cfg.cooldown"><option v-for="m in [5,15,30,60]" :key="m" :value="m">{{m}} 分钟</option></select></div>
      <p>以下默认值为测算示例，请按个人承受能力和券商费率调整。保存后用于新的定时与手动简报，历史报告不重算。</p>
      <div class="row fields">
        <label>单笔风险占总资产（%）<input name="risk" type="number" v-model.number="cfg.plan.risk" min="0.01" max="100" step="0.01"/></label>
        <label>单只仓位上限（%）<input name="single" type="number" v-model.number="cfg.plan.single" min="0.01" max="100" step="0.01"/></label>
        <label>总仓位上限（%）<input name="total" type="number" v-model.number="cfg.plan.total" min="0.01" max="100" step="0.01"/></label>
      </div>
      <div class="row fields">
        <label>止损幅度（%）<input name="stop" type="number" v-model.number="cfg.plan.stop" min="0.01" max="99" step="0.01"/></label>
        <label>止盈幅度（%）<input name="gain" type="number" v-model.number="cfg.plan.gain" min="0.01" max="1000" step="0.01"/></label>
      </div>
      <p>已有持仓按成本计算，个股设置的亏损线优先。新仓按入场区间上沿测算，单笔风险包括买入与止损卖出的估算费用。跳空或无法卖出可能导致实际损失更高。</p>
      <h3>手续费估算</h3>
      <div class="row fields">
        <label>每边佣金（万分之）<input name="commission" type="number" v-model.number="cfg.plan.commission" min="0" max="30" step="0.01"/></label>
        <label>每边最低佣金（元）<input name="minimum" type="number" v-model.number="cfg.plan.minimum" min="0" max="1000" step="0.01"/></label>
      </div>
      <p>沪深主板股票另估双向过户费和卖出印花税，ETF 只估佣金。补仓和减仓记账时请填写实际总费用。</p>
    </section>
    <div class="tip"><CircleHelp :size="17"/>本地计划用六只行业 ETF、主板样本和有效的日线池筛选。缺少报价或资金时会提示观望。资金、风险参数与记账明细不随简报发送，Dot 独立运行。</div>
  </template>
  <template v-if="tab==='AI 服务'">
    <section class="panel stack">
      <h2>研究报告生成方式</h2>
      <div class="providers">
        <button v-for="p in (['local','deepseek','openai'] as const)" :key="p" :class="{chosen:vendor===p}" @click="cfg.provider=p">
          <div class="between"><h3>{{p==='local'?'本地摘要':p==='deepseek'?'DeepSeek':'OpenAI'}}</h3><Check v-if="vendor===p" :size="17"/></div>
          <p>{{p==='local'?'无需密钥 · 规则生成':st.keyStatus[p]+' · 按用量计费'}}</p>
        </button>
      </div>
      <template v-if="vendor!=='local'">
        <div class="row fields"><label>模型标识<input v-model.trim="cfg.models[vendor]" maxlength="96"/></label>
          <button class="secondary" @click="send('key',{vendor})"><KeyRound :size="16"/>配置 API Key</button>
        </div>
        <p class="muted">密钥通过独立系统窗口录入并立即生效，可选存到系统密钥库。模型权限及费用以你的服务商账户为准。</p>
        <div class="tip"><CircleHelp :size="17"/>请求默认仅含指数行情、公开行业 ETF 对比、报告要求和你输入的问题。只访问所选服务商的官方接口，未启用联网搜索。</div>
        <div class="between fieldrow"><div><h3>附带自选行情</h3><p>发送最多 15 只关注标的的名称、价格、涨跌和时间，持仓标的优先。</p></div>
          <input type="checkbox" role="switch" v-model="cfg.shareWatch" aria-label="共享自选行情"/></div>
        <div class="between fieldrow"><div><h3>附带持仓盈亏与风险</h3><p>会发送标的名称、估算盈亏金额及比例、触发风险，可能推算持仓。默认关闭。</p></div>
          <input type="checkbox" role="switch" v-model="cfg.sharePositions" aria-label="共享持仓风险"/></div>
      </template>
      <div v-else class="tip"><Check :size="17"/>行情、持仓分析、提醒与本地简报可独立运行。选择云端模型后，手动解读和定时解读仍需分别开启。</div>
    </section>
  </template>
  <template v-else-if="tab==='行情与数据'">
    <section class="panel">
      <div class="between fieldrow"><div><h2>交易时段自动刷新</h2><p>批量更新指数、自选及当前标的。关闭时可手动刷新，定时简报单独获取行情。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.auto" aria-label="自动刷新"/></div>
      <div class="between fieldrow"><div><h3>刷新间隔</h3><p>仅连续竞价且收到有效新报价时检查穿越，停牌或延迟时暂停。</p></div>
        <select v-model.number="cfg.interval"><option v-for="s in [5,10,15,30,60]" :key="s" :value="s">{{s}} 秒</option></select></div>
      <div class="between fieldrow"><div><h3>系统桌面通知</h3><p>需要允许系统通知。条件提醒始终留在应用内。</p></div>
        <input type="checkbox" role="switch" v-model="cfg.notify" aria-label="系统通知"/></div>
      <div class="between fieldrow"><div><h3>更新交易日历</h3><p>当前覆盖至 {{st.calendarEnd}}，从 BaoStock 查询已发布的当年及次年日历。</p></div>
        <button class="secondary" :disabled="working('bao')" @click="send('sync',{kind:'calendar'})"><CalendarDays :size="16"/>{{working('bao')?'正在同步':'更新日历'}}</button></div>
      <div class="between fieldrow"><div><h3>日历自动补齐</h3><p>未来 45 天覆盖不足时每天自动检查一次。{{st.calendarNeed?'当前后续日期待核对，未确认日期暂停任务。':'近期日历完整。'}}</p></div>
        <input type="checkbox" role="switch" v-model="cfg.autoCalendar" aria-label="日历自动补齐"/></div>
      <div class="between fieldrow"><div><h3>每日自动备份</h3><p>本机每天运行时备份一次。升级时先备份旧账户，不自动清理。{{st.lastBackup?'最近手动或每日备份 '+st.lastBackup.slice(0,19).replace('T',' '):''}}</p></div>
        <input type="checkbox" role="switch" v-model="cfg.dailyBackup" aria-label="每日自动备份"/></div>
      <div class="between fieldrow"><div><h3>个人数据库备份</h3><p>{{st.location}}<br>备份文件位于 backups 子目录，包含自选、持仓和报告。请保护好这些本地文件。</p></div>
        <button class="secondary" @click="send('backup')"><DatabaseBackup :size="16"/>立即备份</button></div>
    </section>
    <div class="tip">腾讯行情提供按需快照与日线，BaoStock 提供盘后筛选数据。请求会携带证券代码，公共数据可能延迟或中断，仅供个人研究。</div>
  </template>
 </template>
</template>
