export type VaultModule = 'knowledge' | 'data' | 'finance'

export const cycleDuration = 26
export function ease(value: number, start = 0, end = 1) {
  const x = Math.max(0, Math.min(1, (value - start) / (end - start)))
  return x * x * x * (x * (x * 6 - 15) + 10)
}

// Analytic critical damping stays stable across frame rates and pause/resume.
export function spring(value: number, speed: number, target: number, frequency: number, dt: number): [number, number] {
  const distance = value - target, coefficient = speed + frequency * distance, decay = Math.exp(-frequency * dt)
  return [target + (distance + coefficient * dt) * decay, (speed - frequency * coefficient * dt) * decay]
}

export function cyclePose(time: number, open: number, manualUntil = 0) {
  const cycle = time % cycleDuration
  return {
    cycle,
    open: time < manualUntil ? 1 : ease(cycle, 3.2, 7.6) * (1 - ease(cycle, 17, 21.4)),
    scatter: .24 * ((1 - ease(cycle, 0, 2.7)) + ease(cycle, 23.3, 26)) * (1 - open),
    focus: [0, 1, 2].map(index => {
      const start = 8.1 + index * 2.8
      return ease(cycle, start, start + .9) * (1 - ease(cycle, start + 1.8, start + 2.7)) * .8
    }),
  }
}
