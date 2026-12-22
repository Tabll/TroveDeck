import assert from 'node:assert/strict'
import test from 'node:test'
import { conversationTarget, MAX_CONVERSATION_SELECTION, useConversationSelection } from '../src/conversationSelection.ts'

const item=(id,patch={})=>({id,title:'Synthetic '+id,archived:false,version:1,...patch})

test('selected conversations keep the reviewed version and title instead of live object references',()=>{
 const selection=useConversationSelection(), source=item('a')
 selection.toggle(source,true)
 source.version=2;source.title='Changed after selection'
 assert.deepEqual(conversationTarget(selection.choices.value[0]),{id:'a',expected_version:1})
 assert.equal(selection.choices.value[0].title,'Synthetic a')
 assert.equal(selection.reconcile([source]),1)
 assert.equal(selection.choices.value.length,0)
})

test('active, removed and externally archived conversations leave selection without selecting new rows',()=>{
 const selection=useConversationSelection(), items=['a','b','c','d'].map(id=>item(id))
 selection.selectLoaded(items,true,'d')
 assert.deepEqual([...selection.ids.value],['a','b','c'])
 assert.equal(selection.reconcile([items[0],item('c',{archived:true}),items[3],item('e')],'a'),3)
 assert.equal(selection.choices.value.length,0)
 selection.toggle(items[3],true,'d');assert.equal(selection.choices.value.length,0)
})

test('batch selection stays bounded and can be cleared across history filters',()=>{
 const selection=useConversationSelection(), items=Array.from({length:105},(_,id)=>item(String(id)))
 selection.selectLoaded(items,true)
 assert.equal(selection.choices.value.length,MAX_CONVERSATION_SELECTION)
 selection.toggle(item('extra'),true);assert.equal(selection.choices.value.length,100)
 selection.toggle(items[0],false);assert.equal(selection.choices.value.length,99)
 selection.clear();assert.equal(selection.ids.value.size,0)
 selection.selectLoaded(items,false);assert.equal(selection.choices.value.length,0)
})
