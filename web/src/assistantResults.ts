import { tr, translatedLabels } from './i18n.ts'
export type SourceScope = {mode:'all'|'libraries'|'documents';library_ids:string[];document_ids:string[];block_ids?:string[];expected_hash?:string;expected_version?:number;ask_only?:boolean}
export const allSources = ():SourceScope => ({mode:'all',library_ids:[],document_ids:[]})
export function scopeLabel(scope:SourceScope) {
 if(scope.block_ids?.length)return tr('仅限所选 {0} 段',scope.block_ids.length)
 return scope.mode==='all'?tr('全部获准资料'):scope.mode==='libraries'?tr('{0} 个资料库', scope.library_ids.length):tr('{0} 篇文档', scope.document_ids.length)
}
export function sourceLocation(location:any) {
 if(!location)return tr('原文片段')
 const range=(start:number,end?:number)=>start+(end&&end!==start?'–'+end:'')
 const page=location.page??location.page_start, row=location.row??location.row_start
 return [
   location.heading_path?.join(' › ')||location.heading||location.section||'',
   page!=null?tr('第 {0} 页',range(page,location.page_end)):'',
   location.slide!=null?tr('第 {0} 张',location.slide):'',location.sheet||'',
   location.table!=null?tr('表 {0}',location.table):'',
   row!=null?tr('第 {0} 行',range(row,location.row_end)):'',
   location.line_start!=null?tr('源文件第 {0} 行',range(location.line_start,location.line_end)):'',
   location.paragraph!=null?tr('段落 {0}',location.paragraph):'',
   location.chunk_position!=null?tr('片段 {0}',location.chunk_position):''
 ].filter(Boolean).join(' · ')||tr('原文片段')
}
export const artifactState:Record<string,string>=translatedLabels({proposed:'待审阅',adopted:'已保存',rejected:'已拒绝',expired:'已失效'})
