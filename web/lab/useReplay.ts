import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { advance, cancel, decide, initial, sequence, type Beat, type Decision } from './replay'
import { stories, type Scenario } from './scenarios'

// One local playback clock. An inactive tab never silently approves or sends anything.
export function useReplay(first: Scenario) {
  const story = shallowRef(stories[first])
  const prompt = ref(story.value.prompt)
  const frame = shallowRef(initial())
  const paused = ref(false)
  const rate = ref(1)
  const elapsed = ref(0)
  const expiresAt = ref(0)
  const revision = ref(0)
  const phase = computed(() => frame.value.phase)
  const running = computed(() => ['queued', 'thinking', 'tools', 'writing', 'executing'].includes(phase.value))
  const reviewing = computed(() => phase.value === 'pending')
  let queue: Beat[] = []
  let timer: number | undefined
  let expiration: number | undefined
  let start = 0, remaining = 0

  function stopClock() {
    window.clearTimeout(timer)
    timer = undefined
  }
  function reset() {
    stopClock()
    window.clearTimeout(expiration)
    paused.value = false
    expiresAt.value = 0
    queue = []
  }
  function apply(beat: Beat) {
    elapsed.value += beat.delay
    frame.value = advance(frame.value, beat)
    if (beat.phase === 'pending') {
      expiresAt.value = Date.now() + 600_000
      expiration = window.setTimeout(() => respond('expire'), 600_000)
    }
  }
  function next() {
    stopClock()
    const beat = queue.shift()
    if (!beat) return
    apply(beat)
    remaining = queue[0]?.delay ?? 0
    if (!queue.length) paused.value = false
    schedule()
  }
  function schedule() {
    if (paused.value || !queue.length || document.hidden) return
    start = performance.now()
    timer = window.setTimeout(next, remaining / rate.value)
  }
  function suspend(speed: number) {
    if (timer != null) remaining = Math.max(0, remaining - (performance.now() - start) * speed)
    stopClock()
  }
  function visibilityChanged() {
    if (document.hidden) suspend(rate.value)
    else if (reviewing.value && Date.now() >= expiresAt.value) respond('expire')
    else schedule()
  }
  watch(rate, (_, old) => { suspend(old); schedule() })
  document.addEventListener('visibilitychange', visibilityChanged)
  onScopeDispose(() => { reset(); document.removeEventListener('visibilitychange', visibilityChanged) })

  function play(id = story.value.id, options: { ready?: boolean; fault?: boolean; text?: string } = {}) {
    reset()
    revision.value++
    story.value = stories[id]
    prompt.value = options.text || story.value.prompt
    frame.value = initial()
    elapsed.value = 0
    const beats = sequence(story.value, options.fault)
    if (options.ready) beats.forEach(apply)
    else {
      queue = beats
      remaining = beats[0]!.delay
      schedule()
    }
  }
  function togglePause() {
    if (!running.value || phase.value === 'executing') return
    paused.value = !paused.value
    if (paused.value) suspend(rate.value)
    else schedule()
  }
  function respond(choice: Decision) {
    const beats = decide(story.value, frame.value, Date.now() >= expiresAt.value ? 'expire' : choice)
    if (!beats.length) return
    reset()
    queue = beats
    next()
  }
  function stop() {
    if (phase.value === 'executing') return
    reset()
    frame.value = cancel(story.value, frame.value)
  }
  return { story, prompt, phase, reviewing, revision, rate, frame, paused, elapsed, running,
    expiresAt, play, stop, respond, togglePause, step: () => { if (paused.value) next() } }
}
