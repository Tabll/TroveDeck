import { tr, translatedLabels } from './i18n.ts'
export const embeddingProtocols = [
  { value: 'openai', get label() { return tr('OpenAI 兼容 · 文本') } },
  { value: 'dashscope', get label() { return tr('DashScope · 图文') } },
  { value: 'jina', get label() { return tr('Jina · 图文') } },
]
export const embeddingStates: Record<string, string> = translatedLabels({ running: '正在重建', paused: '已暂停', failed: '需要处理', ready: '等待切换', completed: '已切换', cancelled: '已取消' })
export function embeddingProgress(job: { total: number; completed: number }) { return job.total ? Math.min(100, Math.floor(job.completed / job.total * 100)) : 100 }
export function embeddingPreset(protocol: string) {
  const common = { protocol, name: '', api_key: '', allow_private: false, send_dimensions: false, query_task: '', document_task: '' }
  if (protocol === 'dashscope') return { ...common, endpoint: 'https://dashscope.aliyuncs.com/api/v1/services/embeddings/multimodal-embedding/multimodal-embedding', model: 'qwen3-vl-embedding', dimensions: 1024, supports_images: true, send_dimensions: true }
  if (protocol === 'jina') return { ...common, endpoint: 'https://api.jina.ai/v1/embeddings', model: 'jina-embeddings-v4', dimensions: 1024, supports_images: true, send_dimensions: true, query_task: 'retrieval.query', document_task: 'retrieval.passage' }
  return { ...common, endpoint: 'https://api.openai.com/v1/embeddings', model: 'text-embedding-3-small', dimensions: 1536, supports_images: false }
}
