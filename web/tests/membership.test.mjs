import assert from 'node:assert/strict'
import test from 'node:test'
import { bytes, quantity, quotaPercent } from '../src/membership.ts'
test('unlimited and zero are distinct for commercial quotas',()=>{
 assert.equal(quantity(null),'不限')
 assert.equal(quantity(0),'0')
 assert.equal(bytes(null),'不限')
 assert.equal(bytes(0),'0 B')
 assert.equal(bytes(104857600),'100 MiB')
 assert.equal(bytes(5368709120),'5 GiB')
 assert.equal(quotaPercent(200,null),0)
 assert.equal(quotaPercent(0,0),0)
 assert.equal(quotaPercent(200,100),100)
 assert.equal(quotaPercent(1,0),100)
})
