import { BlockIdentity, insertPageLink } from '../blockIdentity'
import { Editor } from '@tiptap/core'
import StarterKit from '@tiptap/starter-kit'
import Image from '@tiptap/extension-image'
import { TableKit } from '@tiptap/extension-table'
import { TextStyleKit } from '@tiptap/extension-text-style'
import TextAlign from '@tiptap/extension-text-align'
import { sanitizeArticle, clipboardArticle } from '../richArticle'
import { assistantMarkdown } from '../assistantMarkdown'
import { language, normalizeLanguage, tr } from '../i18n'
import './style.css'

declare global {
  interface Window { nativeEditor?: { postMessage(value: string): void }; webkit?: { messageHandlers: { nativeEditor: { postMessage(value: string): void } } }; kc: typeof controls }
}
const post = (value: object) => (window.nativeEditor || window.webkit?.messageHandlers.nativeEditor)?.postMessage(JSON.stringify(value))
const content = document.getElementById('content')!
const toolbar = document.getElementById('toolbar')!
const errors = document.getElementById('errors')!
let initialized = false, documentKey = ''
let editor: Editor | undefined, mode = '', sourceUrl = '', last = '', sourceKey = '', pending = new Map<string, string>()
const ArticleImage = Image.extend({ addAttributes() { return { ...this.parent?.(),
  pendingId: { default: null, parseHTML: el => el.getAttribute('data-pending-id'), renderHTML: attrs => attrs.pendingId ? { 'data-pending-id': attrs.pendingId } : {} },
  pendingSource: { default: null, parseHTML: el => el.getAttribute('data-pending-source'), renderHTML: attrs => attrs.pendingSource ? { 'data-pending-source': attrs.pendingSource } : {} },
} } })
function changed() { if (editor) { last = editor.getHTML(); post({ type: 'changed', html: last, pending: pending.size }) } }
function paste(html: string) {
  if (!editor) return
  const result = clipboardArticle(html, sourceUrl)
  if (result.images.length > 24) { errors.textContent = tr('每次最多插入 24 张图片'); return }
  for (const image of result.images) pending.set(image.id, image.source)
  editor.chain().focus().insertContent(result.html).run()
  for (const image of result.images) post({ type: 'image', id: image.id, source: image.source })
  changed()
}
function changeImage(id: string, data?: string) {
  if (!editor) return
  editor.state.doc.descendants((node,pos) => {
    if (node.type.name !== 'image' || node.attrs.pendingId !== id) return
    const tx = editor!.state.tr
    if (data) tx.setNodeMarkup(pos,undefined,{ ...node.attrs, src: data, pendingId: null, pendingSource: null })
    else tx.delete(pos,pos+node.nodeSize)
    editor!.view.dispatch(tx); return false
  })
  pending.delete(id); changed()
}
function labelButton(button: HTMLButtonElement, source: string) {
  const label = tr(source)
  button.dataset.label = source
  button.textContent = label
  button.title = label
  button.setAttribute('aria-label', label)
}
function editorAttributes() {
  return { role: 'textbox', 'aria-label': tr('文章正文'), 'aria-multiline': 'true', 'data-placeholder': tr('写下你的想法，或粘贴图文内容…') }
}
function action(label: string, apply: () => void) {
  const button = document.createElement('button'); button.type = 'button'; labelButton(button, label)
  button.addEventListener('mousedown',e=>e.preventDefault()); button.onclick = apply; toolbar.append(button)
}
function setup() {
  toolbar.replaceChildren(); content.replaceChildren(); errors.replaceChildren(); pending.clear()
  editor = new Editor({ element: content, content: '<p></p>',
    extensions: [BlockIdentity, StarterKit.configure({ link: { openOnClick: false, autolink: false, protocols: ['https','http','mailto'] } }), ArticleImage.configure({allowBase64:true}), TableKit, TextStyleKit, TextAlign.configure({types:['heading','paragraph']})],
    editorProps: { attributes: editorAttributes(),
      handlePaste: (_view,event) => { const html=event.clipboardData?.getData('text/html'); if(!html)return false; event.preventDefault(); paste(html); return true },
      transformPastedHTML: html => sanitizeArticle(html, true),
    }, onUpdate: changed,
  })
  action('正文',()=>editor?.chain().focus().setParagraph().run())
  action('H1',()=>editor?.chain().focus().toggleHeading({level:1}).run())
  action('H2',()=>editor?.chain().focus().toggleHeading({level:2}).run())
  action('粗体',()=>editor?.chain().focus().toggleBold().run())
  action('斜体',()=>editor?.chain().focus().toggleItalic().run())
  action('下划线',()=>editor?.chain().focus().toggleUnderline().run())
  action('列表',()=>editor?.chain().focus().toggleBulletList().run())
  action('编号',()=>editor?.chain().focus().toggleOrderedList().run())
  action('引用',()=>editor?.chain().focus().toggleBlockquote().run())
  action('表格',()=>editor?.chain().focus().insertTable({rows:3,cols:2,withHeaderRow:true}).run())
  action('居中',()=>editor?.chain().focus().setTextAlign('center').run())
  action('图片',()=>post({type:'pickImage'}))
  action('撤销',()=>editor?.chain().focus().undo().run())
  action('重做',()=>editor?.chain().focus().redo().run())
}
const controls = {
  configure(value: {mode:string;body:string;dark:boolean;language?:string;fontSize?:number;accent?:string;documentKey?:string;sourceUrl?:string;sources?:object[];disabled?:boolean}) {
    const next = normalizeLanguage(value.language)
    const languageChanged = document.documentElement.lang !== next
    language.value = next
    document.documentElement.lang = next
    document.title = tr('TroveDeck 文档')
    toolbar.setAttribute('aria-label', tr('排版工具'))
    // Changing copy must not recreate the editor, its undo history or uploads.
    if (languageChanged && editor) {
      editor.setOptions({ editorProps: { ...editor.options.editorProps, attributes: editorAttributes() } })
      for (const root of [toolbar, errors]) {
        for (const button of root.querySelectorAll<HTMLButtonElement>('button[data-label]')) labelButton(button, button.dataset.label!)
      }
    }
    document.documentElement.dataset.mode=value.mode; document.documentElement.dataset.theme=value.dark?'dark':'light'; document.documentElement.style.fontSize=`${Math.max(16,Math.min(48,value.fontSize||16))}px`; if(/^#[0-9a-f]{6}$/i.test(value.accent||'')) document.documentElement.style.setProperty('--accent',value.accent!); sourceUrl=value.sourceUrl||''; content.style.whiteSpace=value.mode==='text'?'pre-wrap':''
    if(mode!==value.mode || documentKey!==(value.documentKey||'')) { initialized=false; documentKey=value.documentKey||''; editor?.destroy(); editor=undefined; last=''; mode=value.mode; if(mode==='edit')setup(); else {toolbar.replaceChildren();errors.replaceChildren()} }
    if(editor) {
      if (editor.isEditable === !!value.disabled) editor.setEditable(!value.disabled, false)
      if(!initialized) {initialized=true;last=value.body;editor.commands.setContent(sanitizeArticle(value.body,true),{emitUpdate:false});pending.clear();editor.state.doc.descendants(node=>{if(node.type.name==='image' && node.attrs.pendingId){pending.set(node.attrs.pendingId,node.attrs.pendingSource);post({type:'image',id:node.attrs.pendingId,source:node.attrs.pendingSource})}});post({type:'changed',html:last,pending:pending.size})}
    } else if(languageChanged || last!==value.body || sourceKey!==JSON.stringify(value.sources||[])) { last=value.body;sourceKey=JSON.stringify(value.sources||[]);if(mode==='text')content.textContent=value.body;else content.innerHTML=mode==='html'?sanitizeArticle(value.body):assistantMarkdown(value.body,value.sources||[]) }
    if(!editor) {
      for(const table of content.querySelectorAll('table')) {
        if(table.parentElement?.className==='table-scroll')continue
        const wrapper=document.createElement('div'); wrapper.className='table-scroll'; wrapper.tabIndex=0;wrapper.setAttribute('role','region');wrapper.setAttribute('aria-label',tr('表格，可横向滚动'));table.replaceWith(wrapper);wrapper.append(table)
      }
    }
    resize()
  },
  insertLink(link:{label:string;href:string}) { if(editor&&insertPageLink(editor,link))changed() },
  insertImage(data:string) { if(!/^data:image\/(png|jpeg|webp|gif);base64,/i.test(data))return; editor?.chain().focus().setImage({src:data}).run() },
  imageResult(id:string, data:string, error:string) {
    if(!pending.has(id))return
    if(data) { changeImage(id,data); return }
    const row=document.createElement('div');row.textContent=error||tr('图片归档失败，可重试或移除。')
    const retry=document.createElement('button');labelButton(retry,'重试');retry.onclick=()=>{row.remove();post({type:'image',id,source:pending.get(id)})}
    const remove=document.createElement('button');labelButton(remove,'移除图片');remove.onclick=()=>{changeImage(id);row.remove()}
    row.append(retry,remove);errors.append(row)
  },
  snapshot() { return JSON.stringify({ html: editor?.getHTML() || last, pending: pending.size }) },
  flush() { changed() },
}
window.kc=controls
document.addEventListener('click',event=>{
  const link=(event.target as Element).closest('a'); if(!link)return
  event.preventDefault();post({type:'link',href:link.getAttribute('href')||'',source:link.getAttribute('data-source-id')||''})
})
let size=0
function resize(){const next=Math.ceil(content.scrollHeight + toolbar.offsetHeight + errors.offsetHeight);if(next!==size){size=next;post({type:'height',height:next})}}
new ResizeObserver(resize).observe(content)
post({type:'ready'})
