// Applies keyboard focus containment to every shared modal, including phone layouts.
export function installDialogs() {
  let active: HTMLElement | null = null, previous: HTMLElement | null = null
  let inert: HTMLElement[] = []
  let previousOverflow = ''
  const controls = () => active ? Array.from(active.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),textarea:not(:disabled),summary,a[href],[tabindex="0"]')).filter(x => !x.closest('[inert]') && x.tabIndex >= 0 && x.getClientRects().length) : []
  const observer = new MutationObserver(() => {
    const next = Array.from(document.querySelectorAll<HTMLElement>('[role="dialog"]')).at(-1) || null
    if (next === active) return
    inert.forEach(x => { x.inert = false }); inert = []
    if (next) {
      if (!active) { previous = document.activeElement as HTMLElement; previousOverflow = document.body.style.overflow; document.body.style.overflow = 'hidden' }
      active = next
      let branch: HTMLElement = next
      while (branch.parentElement) {
        for (const sibling of Array.from(branch.parentElement.children)) {
          if (sibling !== branch && sibling instanceof HTMLElement && !sibling.inert) { sibling.inert = true; inert.push(sibling) }
        }
        branch = branch.parentElement
      }
      ;(next.querySelector<HTMLElement>('[autofocus]') || controls()[0])?.focus()
    } else { active = null; document.body.style.overflow = previousOverflow; if (previous?.isConnected) previous.focus(); previous = null }
  })
  observer.observe(document.body, {childList:true,subtree:true,attributes:true,attributeFilter:['role']})
  document.addEventListener('keydown', event => {
    if (!active) return
    if (event.key === 'Escape') { active.querySelector<HTMLButtonElement>('button[data-dialog-close]')?.click(); event.preventDefault() }
    if (event.key === 'Tab') {
      const list = controls(), first = list[0], last = list.at(-1)
      if (event.shiftKey && document.activeElement === first) { last?.focus(); event.preventDefault() }
      else if (!event.shiftKey && document.activeElement === last) { first?.focus(); event.preventDefault() }
    }
  })
}
