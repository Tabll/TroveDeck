import assert from 'node:assert/strict'
import test from 'node:test'
import { JSDOM } from 'jsdom'
import { applyAssistantEvent, tokenText, turnPresentation, runDuration, turnTokenUsage } from '../src/assistant.ts'
const dom = new JSDOM('')
Object.assign(globalThis, { window:dom.window, document:dom.window.document })
const { assistantMarkdown } = await import('../src/assistantMarkdown.ts')

test('citations only link verified references, preserve code and stay numbered by appearance',()=>{
 const a='11111111-1111-4111-8111-111111111111',b='22222222-2222-4222-8222-222222222222',fake='33333333-3333-4333-8333-333333333333'
 const sources=[{id:b,available:true,title:'后出现',location:{page_start:3}},{id:a,available:true,title:'<img src=x onerror=evil()>',location:{paragraph:2}}]
 const body=`事实[[source:${a}]]，补充[[source:${b}]]，重复[[source:${a}]]。伪造[[source:${fake}]]\n\n\`[[source:${a}]]\`\n\n\`\`\`txt\n[[source:${b}]]\n\`\`\``
 const doc=new JSDOM(assistantMarkdown(body,sources)).window.document
 assert.deepEqual([...doc.querySelectorAll('a[data-source-id]')].map(a=>a.textContent),['[1]','[2]','[1]'])
 assert.equal(doc.querySelectorAll('img,[onerror]').length,0)
 assert.match(doc.body.textContent,/未核验引用/)
 assert.equal(doc.querySelector('pre code').textContent.trim(),`[[source:${b}]]`)
 assert.equal(new JSDOM(assistantMarkdown(`[[source:${a}]]`,[{...sources[1],available:false}])).window.document.querySelector('a'),null)
 for(let i=1;i<body.length;i++)assert.doesNotThrow(()=>assistantMarkdown(body.slice(0,i),sources))
})

test('source and artifact SSE replay update one durable identity without executing a command',()=>{
 const run={event_seq:0,blocks:[]}, usage=[]
 applyAssistantEvent(run,{seq:1,kind:'sources',payload:{items:[{id:'s',available:true}]}},usage)
 applyAssistantEvent(run,{seq:2,kind:'artifact',payload:{id:'a',state:'proposed'}},usage)
 assert.equal(applyAssistantEvent(run,{seq:2,kind:'artifact',payload:{id:'a',state:'proposed'}},usage),false)
 applyAssistantEvent(run,{seq:3,kind:'sources',payload:{items:[{id:'s',available:false}]}},usage)
 applyAssistantEvent(run,{seq:4,kind:'artifact',payload:{id:'a',state:'adopted'}},usage)
 assert.equal(run.sources.length,1);assert.equal(run.sources[0].available,false)
 assert.equal(run.artifacts.length,1);assert.equal(run.artifacts[0].state,'adopted');assert.equal(run.blocks.length,0)
})

test('context and candidate SSE preserve approval state and replay idempotently',()=>{
 const run={event_seq:0,blocks:[],state:'awaiting_approval'},usage=[]
 applyAssistantEvent(run,{seq:1,kind:'context',payload:{state:'compacting',input_estimate:9000}},usage)
 assert.equal(run.state,'awaiting_approval');assert.equal(run.context_info.state,'compacting')
 applyAssistantEvent(run,{seq:2,kind:'memory',payload:{id:'candidate',state:'pending'}},usage)
 assert.equal(run.memory_candidate.id,'candidate');assert.equal(run.blocks.length,0)
 assert.equal(applyAssistantEvent(run,{seq:2,kind:'memory',payload:{id:'wrong'}},usage),false)
 assert.equal(run.memory_candidate.id,'candidate')
})

test('maintenance usage shares turn totals without double-counting cached input',()=>{
 const usage=[{purpose:'answer',total_tokens:500,complete:true},{purpose:'context',total_tokens:80,cache_read_tokens:20,complete:true},{purpose:'memory',total_tokens:30,complete:true}]
 assert.deepEqual(turnTokenUsage(usage),{total:610,incomplete:false})
})

test('a service-planned read is separate from the answer with zero or one model call',()=>{
 for(const billed of [false,true]){
  const run={event_seq:0,blocks:[],state:'running',round_count:Number(billed)},usage=[]
  const events=[
   ['tool',{id:'read',name:'kb_list_libraries',state:'proposed',preview:{stream_key:'0:tool:0',planned_by:'service'}}],
   ['tool',{id:'read',name:'kb_list_libraries',state:'completed',preview:{stream_key:'0:tool:0',planned_by:'service'}}],
   ['delta',{key:'1:text',type:'text',delta:'星河资料库'}],
  ]
  if(billed)events.push(['usage',{id:'u1',round:1,complete:true,total_tokens:35}])
  events.push(['status',{state:'completed'}])
  for(let replay=0;replay<2;replay++){
   events.forEach(([kind,payload],i)=>applyAssistantEvent(run,{seq:i+1,kind,payload},usage))
  }
  const view=turnPresentation(run)
  assert.deepEqual(view.final.map(b=>b.text),['星河资料库'])
  assert.deepEqual(view.activity.map(b=>b.state),['completed'])
  assert.equal(usage.length,Number(billed))
  assert.deepEqual(turnTokenUsage(usage),{total:billed?35:null,incomplete:false})
 }
})

test('direct list answer stays visible after a tool with one billed model round',()=>{
 const run={event_seq:0,blocks:[],state:'running',round_count:1},usage=[]
 const apply=(seq,kind,payload)=>applyAssistantEvent(run,{seq,kind,payload},usage)
 apply(1,'delta',{key:'1:tool:0',type:'tool_stream',name:'kb_list_libraries',delta:'{}'})
 apply(2,'usage',{id:'u1',round:1,complete:true,total_tokens:35})
 apply(3,'tool',{id:'read',name:'kb_list_libraries',state:'completed',preview:{stream_key:'1:tool:0'}})
 apply(4,'delta',{key:'2:text',type:'text',delta:'星河资料库'})
 apply(5,'status',{state:'completed'})
 const view=turnPresentation(run)
 assert.deepEqual(view.final.map(b=>b.text),['星河资料库'])
 assert.deepEqual(view.activity.map(b=>b.kind),['tool'])
 assert.deepEqual(turnTokenUsage(usage),{total:35,incomplete:false})
})

test('SSE replay skips duplicates, requires ordered events and replaces streamed tool parameters',()=>{
 const run={event_seq:0,blocks:[],state:'running'},usage=[]
 const apply=(seq,kind,payload)=>applyAssistantEvent(run,{seq,kind,payload},usage)
 apply(1,'delta',{key:'1:text',type:'text',delta:'Hello '});apply(2,'delta',{key:'1:text',type:'text',delta:'world'})
 assert.equal(apply(2,'delta',{key:'1:text',type:'text',delta:'world'}),false)
 assert.equal(run.blocks[0].text,'Hello world')
 apply(3,'delta',{key:'1:tool:1',type:'tool_stream',name:'delete',delta:'{}'})
 apply(4,'tool',{id:'call',name:'delete',state:'pending',arguments:{id:1},preview:{stream_key:'1:tool:1',approval:true}})
 assert.equal(run.blocks.length,2);assert.equal(run.blocks[1].state,'pending')
 apply(5,'status',{state:'awaiting_approval'});assert.equal(run.state,'awaiting_approval')
 apply(6,'usage',{id:'u1',input_tokens:10});apply(7,'usage',{id:'u1',input_tokens:15})
 assert.equal(usage.length,1);assert.equal(usage[0].input_tokens,15)
 assert.throws(()=>apply(9,'status',{state:'completed'}),/不连续/)
 assert.equal(tokenText(null),'未提供');assert.equal(tokenText(0),'0')
})

test('assistant markdown renders readable prose while treating HTML and unsafe URLs as inert',()=>{
 const content='# 标题\n**重点** 和 `代码`\n- 项目\n[资料](/app/knowledge?id=123)\n<script>alert(1)</script>\n[危险](javascript:alert%281%29)\n[转义](https://example.com/\"onmouseover=\"alert)\n```html\n<img src=x onerror=alert(1)>\n```'
 const html=assistantMarkdown(content),doc=new JSDOM(html).window.document
 assert.equal(doc.querySelector('h1').textContent,'标题');assert.equal(doc.querySelectorAll('li').length,1)
 assert.equal(doc.querySelectorAll('script,img,[onmouseover],[onerror]').length,0)
 assert.ok([...doc.querySelectorAll('a')].every(a=>!a.href.startsWith('javascript:')))
 assert.equal(doc.querySelector('a').getAttribute('href'),'/app/knowledge?id=123')
 assert.equal(doc.querySelectorAll('pre').length,1)
})

test('one answer totals all model calls without counting cache and reasoning twice',()=>{
 const usage=[
  {total_tokens:2100,input_tokens:1240,output_tokens:860,cache_read_tokens:320,reasoning_tokens:160,complete:true},
  {total_tokens:350,input_tokens:250,output_tokens:100,cache_write_tokens:100,reasoning_tokens:50,complete:true},
 ]
 assert.deepEqual(turnTokenUsage(usage),{total:2450,incomplete:false})
 assert.deepEqual(turnTokenUsage([{total_tokens:0,complete:true}]),{total:0,incomplete:false})
})

test('missing and interrupted usage never becomes a complete zero or an exact partial total',()=>{
 assert.deepEqual(turnTokenUsage([]),{total:null,incomplete:false})
 assert.deepEqual(turnTokenUsage([{total_tokens:null,complete:false}]),{total:null,incomplete:true})
 assert.deepEqual(turnTokenUsage([{complete:true}]),{total:null,incomplete:true})
 assert.deepEqual(turnTokenUsage([{total_tokens:2100,complete:true},{total_tokens:null,complete:false}]),{total:2100,incomplete:true})
 assert.deepEqual(turnTokenUsage([{total_tokens:2100,complete:false}]),{total:2100,incomplete:true})
})

test('GFM remains well formed during streaming, with tables, nested lists, tasks and code',()=>{
 const source='## 整理结果\n\n1. 阅读\n   - 记录 **重点**\n   - 再核对\n2. 归档\n\n| 项目 | 状态 |\n| --- | --- |\n| 图片 | 完成 |\n\n- [x] 已上传\n- [ ] 待核对\n\n> 引用\n\n~~~python\nprint("<safe>")\n~~~\n\n~~删除线~~ 与 *强调*'
 for(let length=1;length<=source.length;length++)assert.doesNotThrow(()=>assistantMarkdown(source.slice(0,length)))
 const doc=new JSDOM(assistantMarkdown(source)).window.document
 assert.equal(doc.querySelector('ol ul strong').textContent,'重点')
 assert.equal(doc.querySelectorAll('table tbody td').length,2)
 assert.equal(doc.querySelectorAll('input[disabled]').length,2)
 assert.equal(doc.querySelectorAll('input[checked]').length,1)
 assert.equal(doc.querySelector('pre code').textContent,'print("<safe>")\n')
 assert.equal(doc.querySelector('del').textContent,'删除线')
})

test('model markdown cannot load images or run HTML, including encoded URL attacks',()=>{
 const source='![track](https://example.org/pixel)\n[x](javascript&#58;alert(1))\n[x](data:text/html,evil)\n[x](https://user:secret@example.org)\n<img src=x onerror=evil()>\n<svg><a onload=evil()>x</a></svg>\n<iframe src=/app></iframe>\n<input type=password autofocus>\n\n[valid](https://example.org/a)'
 const doc=new JSDOM(assistantMarkdown(source)).window.document
 assert.equal(doc.querySelectorAll('img,svg,iframe,input,script,[onerror],[onload]').length,0)
 assert.equal(doc.querySelectorAll('a').length,2)
 for(const a of doc.querySelectorAll('a')){assert.ok(a.href.startsWith('https://example.org/'));assert.equal(a.rel,'noopener noreferrer')}
})

test('final answer is separated from chronological activity but pending and unknown tools stay visible',()=>{
 const run={state:'completed',created_at:'2026-10-17T00:00:00Z',finished_at:'2026-10-17T00:01:09Z',blocks:[
  {key:'1:reasoning',kind:'reasoning',text:'check'}, {key:'1:text',kind:'text',text:'first read'},
  {key:'1:tool:0',kind:'tool',state:'completed'}, {key:'2:text',kind:'text',text:'answer'},
 ]}
 assert.deepEqual(turnPresentation(run).final.map(b=>b.text),['answer'])
 assert.equal(turnPresentation(run).activity.length,3)
 assert.equal(runDuration(run),'1 分 9 秒')
 run.blocks.push({key:'2:tool:0',kind:'tool',state:'pending'})
 assert.equal(turnPresentation(run).final.length,0)
 assert.equal(turnPresentation(run).attention.length,1)
 run.blocks.at(-1).state='unknown'
 assert.equal(turnPresentation(run).attention.length,1)
})
