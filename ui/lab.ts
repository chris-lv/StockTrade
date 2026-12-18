import {shallowRef} from 'vue'
import type { Quote } from './core'

export type Ranked = {
  code:string,name:string,price:number,pct:number,amount:number,turnover:number,industry?:string,
  pe:number|null,pb:number|null,median:number|null,score:number|null,coverage:number,parts:Record<string,number|null>
}
type Industry = {name:string,standard:string,count:number,pct:number,up:number,amount:number,held:number,
  leaders:{code:string,name:string,pct:number}[]}
type Rank = {day:string,count:number,universe:number,breadth:number|null,rows:Ranked[],industryDay:string,
  industries:Industry[],selected?:Ranked,mix:Record<string,number>,defaults:Record<string,number>}
// 公开榜使用元和固定因子，不复用带持仓市值与个人权重的本地榜类型。
type Scores = Record<string,number|null>
type PublicScore = {rank:number,score:number,coverage:number,contributions:Scores,industry:string}
type PublicStock = PublicScore & {
  code:string,name:string,price_yuan:number,pct:number,amount_yuan:number,turnover:number,
  pe:number|null,median_pe:number|null,parts:Scores,missing:Record<string,string>,previous:PublicScore|null
}
type IndustrySample = {rank:number,pct:number,count:number}
type PublicIndustry = IndustrySample & {
  name:string,up:number,amount_yuan:number,median_pe:number|null,
  leaders:{code:string,name:string,pct:number}[],previous:IndustrySample|null
}
type PublicResearch = {
  day:string,target_date:string,stale:boolean,source:string,rule_version:string,previous_day:string,
  industry_day:string,standard:string,universe:number,count:number,breadth:number,classified:number,
  weights:Record<string,number>,rows:PublicStock[],industries:PublicIndustry[]
}
type Headline = {title:string,time:string,source:string,url:string,tag:string,code:string}
type Headlines = {time:string,rows:Headline[]}
type Rotation = {code:string,name:string,source?:string,one:number,five:number,twenty:number,previous:number,move:number,series:number[]}
type Feeds = {failed?:string[],rotation?:{day:string,rows:Rotation[]},news?:Headlines,notices?:Headlines}
type Diagnosis = {code:string,quote?:Quote,notices?:Headlines,failed:string[],
  bars?:{day:string,trend:string,source?:string,issue?:string,ma:(number|null)[],five:number,twenty:number,vol:number,
    low:number,high:number,close:number,mode:string,series:number[]}}
type Judgment = {code:string,name:string,view:string,reason:string,score:number,price:number}
type Analysis = {id:string,day:string,created:string,title:string,source:string,question:string,
  codes:string[],text:string,items:Judgment[]}
type Outcome = {day?:string,base?:number,mode?:string,source?:string,r1?:number,r5?:number,win1?:boolean,win5?:boolean,adverse?:number,note:string}
export type Sample = Judgment & {id:string,created:string,source:string,title:string,status:string,when:string,eligible:boolean,
  side:string,window?:string,low?:number,high?:number,qty?:number,stop?:number,gain?:number,outcome?:Outcome}
type Review = {items:Sample[],history:Analysis[],day:string}
type BriefObservation = {
  time:string,label:string,signal:boolean,price?:number,quoteTime?:string,source?:string,
  window?:{start:string,end:string,low:number,high:number,ratio:number}
}
// 计划和观察价用万分之一元，次日开收盘沿用日线的元。
type BriefItem = {
  code:string,name:string,side:'buy'|'hold',reason:string,low?:number,high?:number,
  price:number,stop:number,gain:number,quoteTime:string,source:string,status:string,counter:string,ignored:boolean,
  observations:BriefObservation[],alerts:{time:string,label:string}[],
  next:{anchor:string,day:string,note:string,change?:number,open?:number,close?:number,mode?:string,source?:string,time?:string}
}
export type BriefReview = {
  id:number,asOf:string,cutoff:string,active:boolean,kind:string,phase:string,items:BriefItem[],
  related:{id:number,title:string,created:string,day:string,start:string,end:string,count:number,signals:number,alerts:number}[]
}
type Paper = {initial:number,cash:number,assets:number|null,revision:number,realized:number,
  positions:{code:string,qty:number,free:number,value:number|null,cost:number,quote:string,source:string}[],
  history:{code:string,created:string,price:number,qty:number,side:string,fees:number,net:number,realized:number|null}[]}
type Comparison = {issue:string}|{start:string,end:string,count:number,rows:{
  kind:'ma'|'breakout'|'hold',value:number,drawdown:number,excess?:number,fees?:number,trades?:number,wins?:number,exits?:number
}[]}
type Test = {args:{kind:string,code:string,initial:number,fast:number,slow:number,slip:number},fees:number,mode:string,
  comparison?:Comparison,
  source:string,warmup:number,exits:number,wins:number,cached:boolean,size:number,skipped:number,drawdown:number,commission:number,minimum:number,
  curve:{day:string,value:number,base:number}[],
  trades:{signal:string,day:string,side:string,qty:number,price:number,fees:number,profit:number|null}[]}

export const rank=shallowRef<Rank>(),feeds=shallowRef<Feeds>(),diagnosis=shallowRef<Diagnosis>()
export const publicResearch=shallowRef<PublicResearch|{error:string,message:string,target_date:string}>()
export const briefReview=shallowRef<BriefReview>()
export const analysis=shallowRef<Analysis>(),review=shallowRef<Review>(),paper=shallowRef<Paper>(),backtest=shallowRef<Test>()
// 各页结果随请求单独更新，避免大列表跟随行情心跳反复序列化。
export const backtestIssue=shallowRef('')
const results={ranking:rank,publicResearch,feeds,diagnosis,analysis,review,briefReview,paper,backtest,backtestIssue}
export function receiveLab(name:string,raw:string){
  if(Object.hasOwn(results,name))results[name as keyof typeof results].value=JSON.parse(raw)
}
