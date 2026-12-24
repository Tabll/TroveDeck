import { tr } from './i18n.ts'
import { Marked } from 'marked'
import DOMPurify from 'dompurify'
import { sourceLocation } from './assistantResults.ts'

const escape = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
export function assistantLink(value: string) {
  if (/^\/app\/(?:knowledge|todos|calendar|finance)(?:[?#]|$)/.test(value)) return value
  try {
    const url = new URL(value)
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url.href
  } catch { /* A streamed, incomplete link remains ordinary text. */ }
  return ''
}
export function assistantMarkdown(text: string, sources:any[] = []) {
const verified = new Map(sources.map(source=>[source.id,source])),numbers=new Map<string,number>()
const markdown = new Marked({
  gfm: true, breaks: false,
  renderer: {
    html: ({ text }) => escape(text),
    // Model image URLs must never silently contact tracking servers.
    image({ href, text }) {
      const safe = assistantLink(href)
      return safe ? `<a href="${escape(safe)}" target="_blank" rel="noopener noreferrer">${escape(text || tr('查看图片'))}</a>` : escape(text)
    },
    link({ href, tokens }) {
      const text = this.parser.parseInline(tokens), safe = assistantLink(href)
      return safe ? `<a href="${escape(safe)}" target="_blank" rel="noopener noreferrer">${text}</a>` : text
    },
  },
})
  markdown.use({extensions:[{
    name:'citation',level:'inline',start:src=>src.indexOf('[[source:'),
    tokenizer(src){const match=/^\[\[source:([a-f0-9-]{36})\]\]/.exec(src);if(match)return {type:'citation',raw:match[0],id:match[1]}},
    renderer(token){const source=verified.get(token.id);if(!source)return `<span class="assistant-citation-unverified">${escape(tr('[未核验引用]'))}</span>`
      if(!source.available)return `<span class="assistant-citation-unverified">${escape(tr('[来源不可用]'))}</span>`
      if(!numbers.has(source.id))numbers.set(source.id,numbers.size+1)
      const index=numbers.get(source.id)
      return `<a class="assistant-citation" href="#source-${source.id}" data-source-id="${source.id}" aria-label="${escape(tr('来源 {0}：{1}',index,source.title))}" title="${escape(source.title+' · '+sourceLocation(source.location)+(source.historical?tr(' · 历史版本'):''))}">[${index}]</a>`},
  }]})
  return DOMPurify.sanitize(markdown.parse(text, { async: false }), {
    ALLOWED_TAGS: ['p','br','h1','h2','h3','h4','h5','h6','strong','em','del','code','pre','blockquote','ul','ol','li','a','hr','table','thead','tbody','tr','th','td','input','span'],
    ALLOWED_ATTR: ['href','target','rel','start','align','type','checked','disabled','data-source-id','class','title','aria-label'],
    ALLOW_DATA_ATTR: false,
  })
}
