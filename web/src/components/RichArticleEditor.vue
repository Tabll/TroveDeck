<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { EditorContent, useEditor } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import Image from '@tiptap/extension-image'
import { TableKit } from '@tiptap/extension-table'
import { TextStyleKit } from '@tiptap/extension-text-style'
import TextAlign from '@tiptap/extension-text-align'
import { BlockIdentity, insertPageLink } from '../blockIdentity'
import type { InternalLink } from '../documentBlocks'
import DocumentLinkPicker from './DocumentLinkPicker.vue'
import { Files, Bold, Italic, Underline, Strikethrough, List, ListOrdered, Quote, Link, ImagePlus, Table, AlignLeft, AlignCenter, AlignRight, Undo2, Redo2, Eraser, X } from '@lucide/vue'
import { api } from '../api'
import { clipboardArticle, sanitizeArticle, imagePlaceholder, IMAGE_MAX_BYTES, IMAGE_MAX_COUNT, publicLink, type PendingImage } from '../richArticle'

const props = defineProps<{ modelValue: string; libraryId: string; sourceUrl: string; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: string]; state: [state: { busy: boolean; pending: number }] }>()
const busy = ref(false), error = ref(''), failures = ref<Record<string,string>>({}), pendingImages = ref<PendingImage[]>([])
const fileInput = ref<HTMLInputElement>(), replacing = ref(''), linkOpen = ref(false), linkUrl = ref('')
const picking = ref(false), slash = ref(false)
function onSlash() {
  const pos=editor.value?.state.selection.$from
  return pos?.parent.type.name==='paragraph' && pos.parent.textContent==='/' && pos.parentOffset===1
}
function chooseCommand(command:'link'|'heading'|'table'|'code'|'literal'|'cancel') {
  slash.value=false
  const instance=editor.value
  if(!instance || locked.value || !onSlash())return
  const from=instance.state.selection.from
  const chain=instance.chain().focus()
  if(command!=='literal')chain.deleteRange({from:from-1,to:from})
  if(command==='heading')chain.setHeading({level:2})
  if(command==='table')chain.insertTable({rows:3,cols:2,withHeaderRow:true})
  if(command==='code')chain.toggleCodeBlock()
  if(chain.run()&&command==='link')picking.value=true
}
function picked(link:InternalLink){
  picking.value=false
  if (editor.value && !insertPageLink(editor.value,link))error.value=tr('请将光标移到正文后重试。')
}
let alive = true
const ArticleImage = Image.extend({
  addAttributes() {
    return { ...this.parent?.(),
      width: { default: null }, height: { default: null },
      pendingId: { default: null, parseHTML: el => el.getAttribute('data-pending-id'), renderHTML: attrs => attrs.pendingId ? { 'data-pending-id': attrs.pendingId } : {} },
      pendingSource: { default: null, parseHTML: el => el.getAttribute('data-pending-source'), renderHTML: attrs => attrs.pendingSource ? { 'data-pending-source': attrs.pendingSource } : {} },
    }
  },
})
function sync() {
  if (!editor.value) return
  emit('update:modelValue', editor.value.getHTML())
  const images: PendingImage[] = []
  editor.value.state.doc.descendants(node => {
    if (node.type.name === 'image' && node.attrs.pendingId) images.push({ id: node.attrs.pendingId, source: node.attrs.pendingSource, label: node.attrs.alt || tr('图片') })
  })
  pendingImages.value = images
  emitState()
}
function emitState() { emit('state', { busy: busy.value, pending: pendingImages.value.length }) }
function editorAttributes() {
  return { class: 'rich-content rich-editable', role: 'textbox', 'aria-label': tr('文章正文'), 'aria-multiline': 'true', tabindex: '0', 'data-placeholder': tr('直接写作，或把网页文章连同图片一起粘贴到这里…') }
}
const editor = useEditor({
  content: sanitizeArticle(props.modelValue, true),
  extensions: [BlockIdentity, StarterKit.configure({ link: { openOnClick: false, autolink: false, protocols: ['http','https','mailto'] } }),
    ArticleImage.configure({ allowBase64: true }), TableKit.configure({ table: { resizable: false } }),
    TextStyleKit, TextAlign.configure({ types: ['heading','paragraph'] })],
  editorProps: {
    attributes: editorAttributes(),
    handleTextInput: (view,from,to,text)=>{
      if(locked.value || from!==to || editor.value?.isActive('codeBlock'))return false
      if(text==='[' && from>1 && view.state.doc.textBetween(from-1,from)==='['){
        view.dispatch(view.state.tr.delete(from-1,from))
        picking.value=true
        return true
      }
      return false
    },
    handleKeyDown: (_view,event)=>{
      if(event.key==='Escape' && slash.value) {
        event.stopPropagation()
        slash.value=false
        return true
      }
      return false
    },
    handlePaste: (_view, event) => {
      const html = event.clipboardData?.getData('text/html')
      const files = Array.from(event.clipboardData?.files || []).filter(file => file.type.startsWith('image/'))
      if (!html && !files.length) return false
      event.preventDefault()
      if (html) void paste(html)
      else void addFiles(files)
      return true
    },
    handleDrop: (_view, event) => {
      const files = Array.from(event.dataTransfer?.files || []).filter(file => file.type.startsWith('image/'))
      if (!files.length) return false
      event.preventDefault(); void addFiles(files); return true
    },
  },
  onCreate: sync,
  onUpdate: () => {
    // Keep '/' as literal input unless a command actually consumes it.
    slash.value=onSlash()
    sync()
  },
  onSelectionUpdate:()=>{if(!onSlash())slash.value=false},
})
const locked = computed(() => !!props.disabled || busy.value)
watch(editorAttributes, attributes => {
  const instance = editor.value
  if (instance) instance.setOptions({ editorProps: { ...instance.options.editorProps, attributes } })
})
watch(locked, value => editor.value?.setEditable(!value))
watch(() => props.modelValue, value => {
  if (editor.value && value !== editor.value.getHTML()) { editor.value.commands.setContent(sanitizeArticle(value, true), { emitUpdate: false }); sync() }
})
onBeforeUnmount(() => { alive = false; editor.value?.destroy() })
function countImages() { let count=0; editor.value?.state.doc.descendants(node => { if(node.type.name==='image') count++ }); return count }
function selectedImages() {
  const instance=editor.value
  if (!instance) return 0
  let count=0
  const {from,to}=instance.state.selection
  instance.state.doc.nodesBetween(from,to,(node,pos)=>{if(node.type.name==='image' && pos>=from && pos+node.nodeSize<=to) count++})
  return count
}
function changeImage(id: string, attrs?: Record<string,any>) {
  const instance = editor.value
  if (!instance || !alive) return
  instance.state.doc.descendants((node, pos) => {
    if (node.type.name !== 'image' || node.attrs.pendingId !== id) return
    const transaction = instance.state.tr
    if (attrs) transaction.setNodeMarkup(pos, undefined, { ...node.attrs, ...attrs })
    else transaction.delete(pos, pos + node.nodeSize)
    instance.view.dispatch(transaction)
    return false
  })
}
async function importImages(images: PendingImage[]) {
  busy.value = true; emitState()
  try {
    for (const image of images) {
      if (!alive) break
      try {
        if (!props.libraryId) throw new Error(tr('请先选择资料库，再重试这张图片。'))
        if (image.source === 'missing:') throw new Error(tr('无法确定图片原始地址，请补充来源链接后重新粘贴，或上传图片。'))
        const result = await api('libraries/' + props.libraryId + '/article-images', { method:'POST', body:JSON.stringify({source:image.source}) })
        changeImage(image.id, { src: result.data_url, pendingId: null, pendingSource: null })
        delete failures.value[image.id]
      } catch (e: any) { failures.value[image.id] = e.message === 'Failed to fetch' ? tr('网络中断，请重试或上传图片。') : e.message }
    }
  } finally { busy.value = false; emitState() }
}
async function paste(html: string) {
  if (locked.value || !editor.value) return
  error.value = ''
  try {
    const result = clipboardArticle(html, props.sourceUrl)
    if (countImages() - selectedImages() + result.images.length > IMAGE_MAX_COUNT) throw new Error(tr('每篇文章最多 24 张图片，请分段粘贴或先删去部分图片。'))
    editor.value.chain().focus().insertContent(result.html).run()
    await importImages(result.images)
  } catch (e:any) { error.value=e.message }
}
function dataUrl(file: File): Promise<string> {
  return new Promise((resolve,reject) => { const reader=new FileReader(); reader.onload=()=>resolve(String(reader.result)); reader.onerror=()=>reject(new Error(tr('图片文件读取失败'))); reader.readAsDataURL(file) })
}
async function addFiles(files: File[], replaceId = '') {
  if (locked.value || !editor.value) return
  error.value = ''; busy.value = true; emitState()
  try {
    if (countImages() + files.length - (replaceId ? 1 : selectedImages()) > IMAGE_MAX_COUNT) throw new Error(tr('每篇文章最多 24 张图片。'))
    if (files.some(file=>file.size>IMAGE_MAX_BYTES)) throw new Error(tr('每张图片最大 5 MiB，请压缩后上传。'))
    const images: PendingImage[] = []
    for (const file of files) {
      const image = { id: replaceId || crypto.randomUUID(), source: await dataUrl(file), label: file.name || tr('粘贴的图片') }
      if (replaceId) changeImage(replaceId, { pendingSource: image.source, alt: image.label })
      else editor.value.chain().focus().insertContent({ type:'image', attrs:{ src:imagePlaceholder, alt:image.label, pendingId:image.id, pendingSource:image.source } }).run()
      images.push(image)
    }
    await importImages(images)
  } catch (e:any) { error.value = e.message }
  finally { busy.value = false; emitState() }
}
function chooseImage(id = '') { replacing.value = id; fileInput.value?.click() }
async function uploaded(event: Event) { const input=event.target as HTMLInputElement; await addFiles(Array.from(input.files || []), replacing.value); input.value=''; replacing.value='' }
function heading(value: any) { const chain=editor.value?.chain().focus(); if(value==='p') chain?.setParagraph().run(); else chain?.toggleHeading({level:Number(value) as 1|2|3}).run() }
function startLink() { linkUrl.value=editor.value?.getAttributes('link').href || ''; linkOpen.value=!linkOpen.value }
function saveLink() {
  const href=publicLink(linkUrl.value)
  if (linkUrl.value.trim() && !href) { error.value=tr('请填写完整的 HTTP(S) 链接。'); return }
  if (href) editor.value?.chain().focus().extendMarkRange('link').setLink({ href }).run()
  else editor.value?.chain().focus().extendMarkRange('link').unsetLink().run()
  linkOpen.value=false; error.value=''
}
const tools = computed(() => [
  { label:tr('加粗'), icon:Bold, active:'bold', run:()=>editor.value?.chain().focus().toggleBold().run() },
  { label:tr('斜体'), icon:Italic, active:'italic', run:()=>editor.value?.chain().focus().toggleItalic().run() },
  { label:tr('下划线'), icon:Underline, active:'underline', run:()=>editor.value?.chain().focus().toggleUnderline().run() },
  { label:tr('删除线'), icon:Strikethrough, active:'strike', run:()=>editor.value?.chain().focus().toggleStrike().run() },
  { label:tr('无序列表'), icon:List, active:'bulletList', run:()=>editor.value?.chain().focus().toggleBulletList().run() },
  { label:tr('有序列表'), icon:ListOrdered, active:'orderedList', run:()=>editor.value?.chain().focus().toggleOrderedList().run() },
  { label:tr('引用'), icon:Quote, active:'blockquote', run:()=>editor.value?.chain().focus().toggleBlockquote().run() },
])
</script>

<template>
  <div class="rich-editor" :class="{ 'is-disabled': disabled }">
    <div class="rich-toolbar" role="group" :aria-label="tr('文章排版工具')">
      <UiSelect class="rich-format" :aria-label="tr('段落样式')" :model-value="editor?.isActive('heading') ? String(editor.getAttributes('heading').level) : 'p'" :options="[{value:'p',label:tr('正文')},{value:'1',label:tr('一级标题')},{value:'2',label:tr('二级标题')},{value:'3',label:tr('三级标题')}]" :disabled="locked" @change="heading"/>
      <UiButton v-for="tool in tools" :key="tool.label" type="button" class="icon-button" :aria-label="tool.label" :title="tool.label" :aria-pressed="editor?.isActive(tool.active) || false" :disabled="locked" @click="tool.run"><component :is="tool.icon" :size="17"/></UiButton>
      <span class="rich-toolbar-divider"/>
      <UiButton type="button" class="icon-button" :aria-label="tr('左对齐')" :title="tr('左对齐')" :disabled="locked" @click="editor?.chain().focus().setTextAlign('left').run()"><AlignLeft :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('居中')" :title="tr('居中')" :disabled="locked" @click="editor?.chain().focus().setTextAlign('center').run()"><AlignCenter :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('右对齐')" :title="tr('右对齐')" :disabled="locked" @click="editor?.chain().focus().setTextAlign('right').run()"><AlignRight :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('插入站内链接')" :title="tr('插入站内链接')" :disabled="locked" @click="picking=true"><Files :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('编辑链接')" :title="tr('编辑链接')" :disabled="locked" @click="startLink"><Link :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('插入图片')" :title="tr('插入图片')" :disabled="locked" @click="chooseImage()"><ImagePlus :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('插入表格')" :title="tr('插入表格')" :disabled="locked" @click="editor?.chain().focus().insertTable({ rows:3, cols:2, withHeaderRow:true }).run()"><Table :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('清除文字格式')" :title="tr('清除文字格式')" :disabled="locked" @click="editor?.chain().focus().unsetAllMarks().clearNodes().run()"><Eraser :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('撤销')" :title="tr('撤销')" :disabled="locked || !editor?.can().undo()" @click="editor?.chain().focus().undo().run()"><Undo2 :size="17"/></UiButton>
      <UiButton type="button" class="icon-button" :aria-label="tr('重做')" :title="tr('重做')" :disabled="locked || !editor?.can().redo()" @click="editor?.chain().focus().redo().run()"><Redo2 :size="17"/></UiButton>
    </div>
    <div class="rich-toolbar rich-secondary" role="group" :aria-label="tr('文字样式')">
      <UiSelect class="rich-format" :aria-label="tr('字体')" :placeholder="tr('原文字体')" :model-value="editor?.getAttributes('textStyle').fontFamily || ''" :options="[{value:'',label:tr('默认字体')},{value:'serif',label:tr('衬线体')},{value:'sans-serif',label:tr('无衬线体')},{value:'monospace',label:tr('等宽字体')}]" :disabled="locked" @change="value => value ? editor?.chain().focus().setFontFamily(String(value)).run() : editor?.chain().focus().unsetFontFamily().run()"/>
      <UiSelect class="rich-format" :aria-label="tr('字号')" :placeholder="tr('原文字号')" :model-value="editor?.getAttributes('textStyle').fontSize || ''" :options="[{value:'',label:tr('默认字号')}, ...[12,14,16,18,20,24,32].map(n=>({value:n+'px',label:n+' px'}))]" :disabled="locked" @change="value => value ? editor?.chain().focus().setFontSize(String(value)).run() : editor?.chain().focus().unsetFontSize().run()"/>
      <UiSelect class="rich-format" :aria-label="tr('文字颜色')" :placeholder="tr('原文颜色')" :model-value="editor?.getAttributes('textStyle').color || ''" :options="[{value:'',label:tr('默认文字')}, {value:'#975b3e',label:tr('陶土棕')}, {value:'#245b83',label:tr('墨蓝')}, {value:'#39704d',label:tr('松绿')}, {value:'#b34040',label:tr('深红')}, {value:'#716095',label:tr('灰紫')}]" :disabled="locked" @change="value => value ? editor?.chain().focus().setColor(String(value)).run() : editor?.chain().focus().unsetColor().run()"/>
      <UiSelect class="rich-format" :aria-label="tr('文字底色')" :placeholder="tr('原文底色')" :model-value="editor?.getAttributes('textStyle').backgroundColor || ''" :options="[{value:'',label:tr('无底色')},{value:'#fff1b8',label:tr('浅黄底色')},{value:'#dfeee3',label:tr('浅绿底色')},{value:'#e2ecf7',label:tr('浅蓝底色')}]" :disabled="locked" @change="value => value ? editor?.chain().focus().setBackgroundColor(String(value)).run() : editor?.chain().focus().unsetBackgroundColor().run()"/>
    </div>
    <div v-if="linkOpen" class="rich-link-form">
      <UiInput v-model="linkUrl" :aria-label="tr('链接地址')" :placeholder="tr('https://…（留空移除链接）')" :disabled="locked" @keydown.enter.prevent="saveLink"/>
      <UiButton type="button" :disabled="locked" @click="saveLink">{{ tr('应用') }}</UiButton><UiButton type="button" class="icon-button" :aria-label="tr('收起链接输入')" @click="linkOpen=false"><X :size="16"/></UiButton>
    </div>
    <div v-if="editor?.isActive('table')" class="rich-table-actions" role="group" :aria-label="tr('表格操作')">
      <UiButton type="button" :disabled="locked" @click="editor?.chain().focus().addRowAfter().run()">{{ tr('添加行') }}</UiButton>
      <UiButton type="button" :disabled="locked" @click="editor?.chain().focus().addColumnAfter().run()">{{ tr('添加列') }}</UiButton>
      <UiButton type="button" :disabled="locked" @click="editor?.chain().focus().deleteRow().run()">{{ tr('删除行') }}</UiButton>
      <UiButton type="button" :disabled="locked" @click="editor?.chain().focus().deleteColumn().run()">{{ tr('删除列') }}</UiButton>
      <UiButton type="button" :disabled="locked" @click="editor?.chain().focus().deleteTable().run()">{{ tr('删除表格') }}</UiButton>
    </div>
    <DocumentLinkPicker v-if="picking" :library-id="libraryId" @close="picking=false" @pick="picked"/>
    <div v-if="slash" class="rich-table-actions" @keydown.esc.stop="slash=false">
      <UiButton type="button" @click="chooseCommand('link')">{{tr('站内链接')}}</UiButton>
      <UiButton type="button" @click="chooseCommand('heading')">{{tr('二级标题')}}</UiButton>
      <UiButton type="button" @click="chooseCommand('table')">{{tr('表格')}}</UiButton>
      <UiButton type="button" @click="chooseCommand('code')">{{tr('代码块')}}</UiButton>
      <UiButton type="button" @click="chooseCommand('literal')">{{tr('输入 /')}}</UiButton>
      <UiButton type="button" @click="chooseCommand('cancel')">{{tr('取消')}}</UiButton>
    </div>
    <EditorContent :editor="editor"/>
    <input ref="fileInput" type="file" accept="image/png,image/jpeg,image/gif,image/webp" :multiple="!replacing" class="screen-reader" tabindex="-1" @change="uploaded">
  </div>
  <p v-if="error" class="inline-error" role="alert">{{error}}</p>
  <div v-if="pendingImages.length" class="rich-import-status" aria-live="polite">
    <p>{{busy ? tr('正在归档图片，请保持页面打开…') : tr('以下图片需要处理，完成后即可保存文章。')}}</p>
    <div v-for="image in pendingImages" :key="image.id" class="rich-image-issue">
      <div><strong>{{image.label}}</strong><small>{{failures[image.id] || (busy ? tr('读取中…') : tr('图片尚未归档'))}}</small></div>
      <div class="inline-actions"><UiButton type="button" :disabled="locked" @click="importImages([image])">{{ tr('重试') }}</UiButton><UiButton type="button" :disabled="locked" @click="chooseImage(image.id)">{{ tr('补传') }}</UiButton><UiButton type="button" :disabled="locked" @click="changeImage(image.id)">{{ tr('移除') }}</UiButton></div>
    </div>
  </div>
</template>
