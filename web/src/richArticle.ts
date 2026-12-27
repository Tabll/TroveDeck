import { tr } from './i18n.ts'
import { parsePageLink, validBlockId } from './documentBlocks.ts'
import DOMPurify from 'dompurify'

export const ARTICLE_MAX_BYTES = 20 * 1024 * 1024
export const IMAGE_MAX_BYTES = 5 * 1024 * 1024
export const IMAGE_MAX_COUNT = 24
export const imagePlaceholder = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const styles = ['color', 'background-color', 'font-family', 'font-size', 'font-weight', 'font-style', 'text-decoration', 'text-align', 'line-height']
const tags = ['p','br','h1','h2','h3','h4','h5','h6','strong','b','em','i','u','s','del','span','blockquote','pre','code','ul','ol','li','a','hr','img','table','thead','tbody','tfoot','tr','th','td','sub','sup','div','figure','figcaption']
export interface PendingImage { id: string; source: string; label: string }

export function publicLink(value: string, base?: string): string {
  try {
    const url = new URL(value, base || undefined)
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : ''
  } catch { return '' }
}

// Both saved HTML and clipboard HTML are untrusted. Never attach unsanitized nodes to the page.
export function sanitizeArticle(value: string, pending = false): string {
  const html = DOMPurify.sanitize(value, {
    ALLOWED_TAGS: tags,
    ALLOWED_ATTR: ['data-kc-block','style','href','title','src','alt','width','height','colspan','rowspan','colwidth','start',
      ...(pending ? ['data-pending-id','data-pending-source'] : [])],
    ALLOW_DATA_ATTR: false,
  })
  const doc = new DOMParser().parseFromString(html, 'text/html')
  doc.body.querySelectorAll<HTMLElement>('[style]').forEach(node => {
    const safe = document.createElement('span').style
    for (const key of styles) {
      const value = node.style.getPropertyValue(key)
      if (!value || /url\s*\(|expression\s*\(|var\s*\(/i.test(value)) continue
      if (key === 'font-size' && !/^(\d{1,2}(\.\d+)?(px|pt)|[1-3](\.\d+)?(em|rem)|small|medium|large|x-large)$/i.test(value)) continue
      if (key === 'line-height' && !/^(normal|[1-3](\.\d+)?|\d{1,2}(px|pt))$/i.test(value)) continue
      safe.setProperty(key, value)
    }
    node.setAttribute('style', safe.cssText)
  })
  doc.body.querySelectorAll('[data-kc-block]').forEach(node=>{
    if (!validBlockId(node.getAttribute('data-kc-block'))) node.removeAttribute('data-kc-block')
  })
  doc.body.querySelectorAll('a').forEach(link => {
    if(parsePageLink(link.getAttribute('href')||'')){link.removeAttribute('target');return}
    if (!publicLink(link.getAttribute('href') || '') && !/^mailto:[^\s<>]+$/i.test(link.getAttribute('href') || '')) link.removeAttribute('href')
    link.setAttribute('rel', 'noopener noreferrer')
    link.setAttribute('target', '_blank')
  })
  doc.body.querySelectorAll('img').forEach(img => {
    if (!/^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/.test(img.getAttribute('src') || '')) {
      img.replaceWith(doc.createTextNode(tr('[图片未归档：{0}]', img.alt || tr('请重新粘贴或上传图片'))))
    }
  })
  return doc.body.innerHTML
}

export function clipboardArticle(value: string, sourceUrl: string): { html: string; images: PendingImage[] } {
  if (new TextEncoder().encode(value).length > ARTICLE_MAX_BYTES) throw new Error(tr('粘贴内容超过 20 MiB，请拆分后粘贴。'))
  // Parsing is inert; sources are replaced before any element enters the editor DOM.
  const doc = new DOMParser().parseFromString(DOMPurify.sanitize(value, {
    ALLOWED_TAGS: [...tags, 'article', 'section', 'main', 'header', 'footer', 'small', 'caption'],
    ALLOWED_ATTR: ['style','href','title','src','srcset','alt','width','height','colspan','rowspan','colwidth','start','data-src','data-original','data-lazy-src'],
    ALLOW_DATA_ATTR: false,
  }), 'text/html')
  const images: PendingImage[] = []
  doc.body.querySelectorAll('img').forEach((img, index) => {
    const original = img.getAttribute('data-original') || img.getAttribute('data-src') || img.getAttribute('data-lazy-src') || img.getAttribute('src') || img.getAttribute('srcset')?.split(',')[0]?.trim().split(/\s/)[0] || ''
    const source = original.startsWith('data:') ? original : publicLink(original, sourceUrl)
    const id = crypto.randomUUID()
    images.push({ id, source: source || 'missing:', label: img.alt || tr('图片 {0}', index + 1) })
    img.setAttribute('src', imagePlaceholder)
    img.setAttribute('data-pending-id', id)
    img.setAttribute('data-pending-source', source || 'missing:')
    img.removeAttribute('srcset')
  })
  doc.body.querySelectorAll('a').forEach(a => {
    const href = a.getAttribute('href') || ''
    if (!parsePageLink(href) && !href.startsWith('mailto:')) a.setAttribute('href', publicLink(href, sourceUrl))
  })
  doc.body.querySelectorAll<HTMLElement>('p,h1,h2,h3,h4,h5,h6').forEach(node => {
    if (node.style.textAlign) return
    for (let parent=node.parentElement; parent && parent!==doc.body; parent=parent.parentElement) {
      if (parent.style.textAlign) { node.style.textAlign=parent.style.textAlign; break }
    }
  })
  // Webpages often put typography on a surrounding div or paragraph. Carry it to text marks.
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT)
  const texts: Text[] = []
  while (walker.nextNode()) texts.push(walker.currentNode as Text)
  for (const node of texts) {
    if (!node.textContent?.trim() || node.parentElement?.closest('pre,code')) continue
    const parents: HTMLElement[] = []
    for (let p = node.parentElement; p && p !== doc.body; p = p.parentElement) parents.unshift(p)
    const span = doc.createElement('span')
    const heading = node.parentElement?.closest('h1,h2,h3,h4,h5,h6')
    for (const parent of parents) for (const key of styles.filter(x => x !== 'text-align')) {
      if (key === 'font-size' && heading && parent !== heading && parent.contains(heading)) continue
      const value = parent.style.getPropertyValue(key)
      if (value) span.style.setProperty(key, value)
    }
    if (span.style.cssText) { node.replaceWith(span); span.appendChild(node) }
  }
  return { html: sanitizeArticle(doc.body.innerHTML, true), images }
}
