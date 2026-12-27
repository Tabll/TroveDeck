import { Extension, type Editor } from '@tiptap/core'
import { Plugin } from '@tiptap/pm/state'
import { parsePageLink, validBlockId, type InternalLink } from './documentBlocks.ts'

// An ID comes only from the server for a published block. New paragraphs including
// the right half of a split get their own identities on the next publication.
export const BlockIdentity = Extension.create({
  name:'blockIdentity',
  addProseMirrorPlugins() {
    return [new Plugin({
      // ProseMirror copies all node attributes for a mid-node split. Tiptap's
      // keepOnSplit applies to a new default node at the end of a paragraph.
      // Fix duplicates in the same undo step, before emitting draft HTML.
      appendTransaction(transactions, before, after) {
        if (!transactions.some(t => t.docChanged)) return null
        const seen = new Map<string, number>()
        const extra = new Map<string, number[]>()
        after.doc.descendants((node, pos) => {
          const id = node.attrs.blockId
          if (!id) return
          if (!seen.has(id)) seen.set(id, pos)
          else {
            const positions = extra.get(id) ?? [seen.get(id)!]
            positions.push(pos)
            extra.set(id, positions)
          }
        })
        if (!extra.size) return null
        const keep = new Map<string, number>()
        before.doc.descendants(node => {
          const id = node.attrs.blockId
          if (!extra.has(id)) return
          const exact = extra.get(id)!.find(pos => node.eq(after.doc.nodeAt(pos)!))
          if (exact !== undefined) keep.set(id, exact)
        })
        const tr = after.tr
        for (const [id, positions] of extra) {
          for (const pos of positions) {
            if (pos !== (keep.get(id) ?? positions[0])) tr.setNodeAttribute(pos, 'blockId', null)
          }
        }
        return tr
      },
    })]
  },
  addGlobalAttributes() {
    return [{
      types:['paragraph','heading','codeBlock','horizontalRule','image','table'],
      attributes:{
        blockId:{
          default:null,keepOnSplit:false,
          parseHTML: node=>{const id=node.getAttribute('data-kc-block');return validBlockId(id)?id:null},
          renderHTML: attrs=>validBlockId(attrs.blockId)?{'data-kc-block':attrs.blockId}:{},
        },
      },
    }]
  },
})

export function insertPageLink(editor:Editor, link:InternalLink) {
  if(!editor.isEditable || !parsePageLink(link.href) || !link.label.trim())return false
  return editor.chain().focus().insertContent([
    {type:'text',text:link.label,marks:[{type:'link',attrs:{href:link.href}}]},
    {type:'text',text:' '},
  ]).unsetLink().run()
}
