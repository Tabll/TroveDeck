import assert from 'node:assert/strict'
import test from 'node:test'
import { useDocumentSelection, lifecyclePayload } from '../src/documentSelection.ts'

const doc = (id, extra = {}) => ({ id, title:id, library_id:'library', lifecycle_version:1, content_hash:'a'.repeat(64), ...extra })

test('select page skips confirmed purges and makes an explicit snapshot', () => {
  const selection = useDocumentSelection()
  const first = doc('one'), second = doc('two'), pending = doc('purging', {purge_requested_at:'now'})
  selection.selectPage([first, second, pending], true)
  first.lifecycle_version = 9
  assert.deepEqual(selection.choices.value.map(row => row.id), ['one','two'])
  assert.equal(selection.choices.value[0].lifecycle_version, 1)
  selection.toggle(pending, true)
  assert.equal(selection.choices.value.length, 2)
  selection.selectPage([first, second], false)
  assert.equal(selection.choices.value.length, 0)
})

test('refresh drops edited, moved, missing and newly purging items without selecting new rows', () => {
  const selection = useDocumentSelection()
  const docs = ['same','edited','moved','missing','purging','state','renamed'].map(id => doc(id))
  selection.selectPage(docs, true)
  const refreshed = [doc('same',{status:'ready'}), doc('edited',{content_hash:'b'.repeat(64)}),
    doc('moved',{library_id:'other'}), doc('purging',{purge_requested_at:'now'}),
    doc('state',{lifecycle_version:3}), doc('renamed',{title:'renamed title'}), doc('new')]
  assert.equal(selection.reconcile(refreshed), 6)
  assert.deepEqual([...selection.ids.value], ['same'])
})

test('toggle is unique and clear removes page scope', () => {
  const selection = useDocumentSelection()
  selection.toggle(doc('one'),true)
  selection.toggle(doc('one'),true)
  selection.toggle(doc('two'),true)
  selection.toggle(doc('one'),false)
  assert.deepEqual([...selection.ids.value], ['two'])
  selection.clear()
  assert.equal(selection.choices.value.length,0)
})

test('lifecycle request retains the selected version without body or unrelated metadata', () => {
  assert.deepEqual(lifecyclePayload(doc('one', {body:'private', lifecycle_version:4})), {
    document_id:'one', expected_version:4, expected_hash:'a'.repeat(64),
  })
})
