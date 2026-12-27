import { tr } from './i18n.ts'

export interface PageBlock {
  document_id:string
  block_id:string
  merged_from?:string
  position:number
  kind:string
  text:string
  text_hash:string
  editable:boolean
  truncated:boolean
}
export interface ParagraphSuggestion {
  block_id:string
  position:number
  before:string
  replacement:string
  reason:string
  source_id?:string
}
export type InternalLink = { href:string; label:string }
export type DraftTarget = { id:string; library_id:string; document_id?:string }

const uuid = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
const internal = new RegExp('^/app/knowledge\\?id=('+uuid+')(?:&block=('+uuid+')(&embed=1)?)?$')
export const validBlockId = (id:unknown): id is string => typeof id==='string' && new RegExp('^'+uuid+'$').test(id)

// Transport metadata is stripped before publication. The service verifies
// actual markup, counts all bytes against quota, and checks the packed original.
export function fitsEditorBody(body:string,format:string,limit:number) {
  const bytes=new TextEncoder().encode(body).length
  if (bytes<=limit) return true
  const markerBytes=' data-kc-block=""'.length+36
  if (format!=='html'||bytes>limit+10000*markerBytes) return false
  const ids=new Set<string>()
  for (const match of body.matchAll(new RegExp(' data-kc-block="('+uuid+')"','g'))) {
    ids.add(match[1])
    if(bytes-ids.size*markerBytes<=limit)return true
  }
  return false
}

export function parsePageLink(href:string) {
  const found=internal.exec(href)
  return found ? {id:found[1]!,block:found[2],embedded:!!found[3]} : null
}

export function pageLink(id:string,block?:string,embed=false) {
  if(!validBlockId(id) || (block && !validBlockId(block)) || (embed && !block)) throw Error(tr('无效的段落链接'))
  return '/app/knowledge?id='+id+(block?'&block='+block+(embed?'&embed=1':''):'')
}

export function linkText(link:InternalLink,format:string) {
  if(!parsePageLink(link.href)) throw Error(tr('无效的段落链接'))
  return format==='markdown'
    ? '['+link.label.replace(/([\\\x60*_\[\]<>])/g,'\\$1').replace(/[\r\n]/g,' ')+']('+link.href+')'
    : link.label+' '+link.href+' '
}

export function paragraphInput(doc:{id:string;content_hash:string;lifecycle_version:number},items:PageBlock[],ask:boolean,model:string,instruction:string) {
  if (!items.length || items.length>20 || items.some(b=>b.document_id!==doc.id || !validBlockId(b.block_id) || (!ask&&!b.editable)) ||
      new Set(items.map(i=>i.block_id)).size!==items.length || !instruction.trim() || !model)
    throw Error(tr('请检查段落、模型和要求。'))
  return {document_id:doc.id,expected_hash:doc.content_hash,expected_version:doc.lifecycle_version,
    block_ids:items.map(i=>i.block_id),ask_only:ask,instruction:instruction.trim(),connection_id:model}
}

export function paragraphDecision(artifact:any,selected:number[],reject=false) {
  if (artifact.kind!=='paragraphs' || artifact.state!=='proposed') throw Error(tr('此提案已处理，请刷新。'))
  const identity={expected_version:artifact.version,fingerprint:artifact.fingerprint}
  if (reject) return {...identity,operation:'reject',confirmed:false}
  if(artifact.conflict || artifact.source_unavailable || !selected.length || new Set(selected).size!==selected.length ||
    selected.some(i=>!Number.isInteger(i)||i<0||i>=artifact.payload.changes.length))
    throw Error(tr('请先核对并勾选需要采纳的段落。'))
  return {...identity,operation:'paragraphs',confirmed:true,library_id:artifact.payload.library_id,selected:[...selected]}
}
