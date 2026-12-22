export type SourceScope = {mode:'all'|'libraries'|'documents';library_ids:string[];document_ids:string[]}
export const allSources = ():SourceScope => ({mode:'all',library_ids:[],document_ids:[]})
export function scopeLabel(scope:SourceScope) {
 return scope.mode==='all'?'全部获准资料':scope.mode==='libraries'?`${scope.library_ids.length} 个资料库`:`${scope.document_ids.length} 篇文档`
}
export function sourceLocation(location:any) {
 if(!location)return '原文片段'
 const page=location.page??location.page_start
 return [page!=null?`第 ${page}${location.page_end&&location.page_end!==page?'–'+location.page_end:''} 页`:'',location.slide!=null?`第 ${location.slide} 张`:'',location.sheet||'',location.heading||location.section||'',location.paragraph!=null?`段落 ${location.paragraph}`:'',location.chunk_position!=null?`片段 ${location.chunk_position}`:''].filter(Boolean).join(' · ')||'原文片段'
}
export const artifactState:Record<string,string>={proposed:'待审阅',adopted:'已保存',rejected:'已拒绝',expired:'已失效'}
