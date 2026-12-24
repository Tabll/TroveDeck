import { tr, translatedLabels } from './i18n.ts'
export type SourceScope = {mode:'all'|'libraries'|'documents';library_ids:string[];document_ids:string[]}
export const allSources = ():SourceScope => ({mode:'all',library_ids:[],document_ids:[]})
export function scopeLabel(scope:SourceScope) {
 return scope.mode==='all'?tr('全部获准资料'):scope.mode==='libraries'?tr('{0} 个资料库', scope.library_ids.length):tr('{0} 篇文档', scope.document_ids.length)
}
export function sourceLocation(location:any) {
 if(!location)return tr('原文片段')
 const page=location.page??location.page_start
 return [page!=null?tr('第 {0} 页',page+(location.page_end&&location.page_end!==page?'–'+location.page_end:'')):'',location.slide!=null?tr('第 {0} 张',location.slide):'',location.sheet||'',location.heading||location.section||'',location.paragraph!=null?tr('段落 {0}',location.paragraph):'',location.chunk_position!=null?tr('片段 {0}',location.chunk_position):''].filter(Boolean).join(' · ')||tr('原文片段')
}
export const artifactState:Record<string,string>=translatedLabels({proposed:'待审阅',adopted:'已保存',rejected:'已拒绝',expired:'已失效'})
