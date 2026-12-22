import assert from 'node:assert/strict'
import test from 'node:test'
import { embeddingPreset, embeddingProgress } from '../src/embedding.ts'

test('changing protocol starts with empty credentials and compatible modality and tasks', () => {
  const original = embeddingPreset('jina'); original.api_key = 'synthetic'; original.allow_private = true
  const text = embeddingPreset('openai')
  assert.equal(text.api_key, '')
  assert.equal(text.allow_private, false)
  assert.equal(text.supports_images, false)
  assert.equal(text.query_task, '')
  assert.equal(text.send_dimensions, false)
  assert.equal(embeddingPreset('jina').query_task, 'retrieval.query')
  assert.equal(embeddingPreset('jina').document_task, 'retrieval.passage')
  assert.equal(embeddingPreset('dashscope').supports_images, true)
})
test('index progress counts complete documents and supports an empty library', () => {
  assert.equal(embeddingProgress({ total: 4, completed: 1 }), 25)
  assert.equal(embeddingProgress({ total: 0, completed: 0 }), 100)
})
