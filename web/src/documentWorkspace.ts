import { tr } from './i18n.ts'
import { sanitizeArticle } from './richArticle.ts'
import { assistantMarkdown } from './assistantMarkdown.ts'

export interface DocumentItem {
  id: string; title: string; library_id: string; source_path: string; content_hash: string
  lifecycle_version: number; parent_id: string | null; labels: string[]; favorite: boolean
  search_enabled: boolean; status: string; updated_at: string; byte_size: number
  active_revision?: string | null; trashed_at?: string | null; purge_requested_at?: string | null
  error_code?: string | null; purge_error?: string | null; children_count?: number
  [key: string]: any
}
export const documentTemplates = [
  {id:'blank', get name() { return tr('空白页面') }, get description() { return tr('从一个想法开始') }, body:''},
  {id:'meeting', get name() { return tr('会议记录') }, get description() { return tr('议题、结论与行动项') }, get body() { return tr('<h2>会议信息</h2><p>日期 · 参与人 · 会议目标</p><h2>讨论议题</h2><ul><li><p>需要讨论的问题</p></li></ul><h2>决定与共识</h2><p>记录本次会议达成的结论。</p><h2>下一步行动</h2><table><tbody><tr><th>事项</th><th>负责人</th><th>截止时间</th></tr><tr><td>待办事项</td><td>待确认</td><td>待确认</td></tr></tbody></table>') }},
  {id:'project', get name() { return tr('项目说明') }, get description() { return tr('背景、目标与实施计划') }, get body() { return tr('<h2>项目背景</h2><p>我们希望解决什么问题？</p><h2>目标与范围</h2><ul><li><p>目标与成功标准</p></li><li><p>本次包含的工作</p></li></ul><h2>方案与里程碑</h2><table><tbody><tr><th>阶段</th><th>交付内容</th><th>负责人</th></tr><tr><td>第一阶段</td><td>待完善</td><td>待确认</td></tr></tbody></table><h2>相关资料</h2><p>补充参考链接与关联记录。</p>') }},
  {id:'note', get name() { return tr('知识笔记') }, get description() { return tr('整理重点，留下自己的理解') }, get body() { return tr('<h2>核心观点</h2><p>用自己的话总结最值得记住的内容。</p><h2>内容整理</h2><ul><li><p>关键概念与例子</p></li></ul><blockquote><p>值得保留的一句话。</p></blockquote><h2>我的思考</h2><p>它与已有经验有什么联系？可以怎样应用？</p><h2>参考资料</h2><p>记录来源，方便以后继续阅读。</p>') }},
]
export function formatKind(path: string) {
  const ext = path.split('.').at(-1)?.toLowerCase() || ''
  return ({html:tr('页面'),htm:tr('页面'),md:'Markdown',txt:tr('文本'),pdf:'PDF',docx:'Word',xlsx:'Excel',pptx:'PowerPoint',png:tr('图片'),jpg:tr('图片'),jpeg:tr('图片'),webp:tr('图片')} as Record<string,string>)[ext] || ext.toUpperCase() || tr('文件')
}
export function documentStatus(doc: DocumentItem) {
  if(doc.purge_requested_at) return doc.purge_error ? tr('等待清理') : tr('清理中')
  if(doc.trashed_at) return tr('回收站')
  return ({ready:tr('已就绪'),queued:tr('等待处理'),processing:tr('处理中'),failed:tr('需要处理'),quarantined:tr('已隔离')} as Record<string,string>)[doc.status] || doc.status
}
export function documentBody(body: string, format: string, headingPrefix = 'document-heading') {
  const safe = format === 'html' ? sanitizeArticle(body) : format === 'markdown' ? assistantMarkdown(body) : ''
  if (!safe) return {html:'', headings:[], minutes:Math.max(1,Math.ceil(body.length / 500))}
  const doc = new DOMParser().parseFromString(safe,'text/html')
  const headings = [...doc.body.querySelectorAll('h1,h2,h3,h4')].map((node,index)=>{
    node.id = `${headingPrefix}-${index}`
    return {id:node.id,title:node.textContent || tr('章节'),level:Number(node.tagName.slice(1))}
  })
  return {html:doc.body.innerHTML,headings,minutes:Math.max(1,Math.ceil((doc.body.textContent || '').length / 500))}
}
export function parseLabels(text: string) { return [...new Set(text.split(/[,，]/).map(x=>x.trim()).filter(Boolean))] }
