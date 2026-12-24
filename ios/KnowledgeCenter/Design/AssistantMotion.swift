import SwiftUI

struct AssistantStyle {
    var layout: AssistantLayout = .flow
    var mark: AssistantMark = .bloom
    var reduced = false
    var tint = KC.accent
    var transition: Animation? { reduced ? nil : .smooth(duration: 0.22) }
}

extension EnvironmentValues {
    @Entry var assistantStyle = AssistantStyle()
}

/// Only the small mark redraws. Long transcripts, hidden tabs and static symbols need no timer.
struct AgentMark: View {
    @Environment(\.assistantStyle) private var style
    @Environment(\.scenePhase) private var phase
    @Environment(\.accessibilityReduceMotion) private var systemReduced
    var kind: AssistantMark? = nil
    var size: CGFloat = 22
    var active = false

    var body: some View {
        Group {
            if active && !style.reduced && !systemReduced && phase == .active {
                TimelineView(.animation(minimumInterval: 1 / 30)) { timeline in
                    glyph(at: timeline.date.timeIntervalSinceReferenceDate)
                }
            } else {
                glyph(at: nil)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    private func glyph(at seconds: Double?) -> some View {
        let mark = kind ?? style.mark
        let color = style.tint
        return Canvas { context, bounds in
            let scale = min(bounds.width, bounds.height) / 24
            context.scaleBy(x: scale, y: scale)
            context.translateBy(x: 12, y: 12)
            let t = (seconds ?? 0).truncatingRemainder(dividingBy: 2.8) / 2.8
            func ease(_ x: Double) -> Double {
                let u = min(1, max(0, x))
                return u * u * (3 - 2 * u)
            }
            switch mark {
            case .bloom:
                let tuck = ease((t - 0.57) / 0.11)
                let turn = ease((t - 0.68) / 0.26)
                context.rotate(by: .degrees(8 * tuck + 82 * turn))
                let zoom = 1 - 0.17 * (tuck - turn)
                context.scaleBy(x: zoom, y: zoom)
                for index in 0..<4 {
                    let position = [(-5.5, -5.5), (5.5, -5.5), (5.5, 5.5), (-5.5, 5.5)][index]
                    let tick = (t + 1 - Double(index) / 14).truncatingRemainder(dividingBy: 1)
                    let pulse = ease(tick / 0.15) - ease((tick - 0.15) / 0.23)
                    let side = seconds == nil ? 7 : 6.58 + 0.91 * pulse
                    let rect = CGRect(x: position.0 - side / 2, y: position.1 - side / 2, width: side, height: side)
                    let path = Path(roundedRect: rect, cornerRadius: 1.4)
                    let alpha = seconds == nil ? (index == 1 ? 0.68 : 0.13) : 0.12 + 0.83 * pulse
                    context.fill(path, with: .color(color.opacity(alpha)))
                    context.stroke(path, with: .color(color.opacity(seconds == nil ? 1 : 0.75 + 0.25 * pulse)), lineWidth: 1.9)
                }
            case .orbit:
                context.rotate(by: .degrees(t * 360))
                var ring = Path()
                for start in [24.0, 204.0] {
                    ring.addArc(center: .zero, radius: 9, startAngle: .degrees(start), endAngle: .degrees(start + 132), clockwise: false)
                    context.stroke(ring, with: .color(color), style: StrokeStyle(lineWidth: 1.8, lineCap: .round))
                    ring = Path()
                }
                for x in [-9.0, 9.0] {
                    context.stroke(Path(ellipseIn: CGRect(x: x - 2, y: -2, width: 4, height: 4)), with: .color(color), lineWidth: 1.7)
                }
                let r = seconds == nil ? 2.5 : 2.3 - 0.6 * cos(t * .pi * 4)
                context.fill(Path(ellipseIn: CGRect(x: -r, y: -r, width: r * 2, height: r * 2)), with: .color(color))
            case .wave:
                for (index, height) in [6.0, 12, 19, 10, 15, 5].enumerated() {
                    let beat = ((seconds ?? 0) + Double(index) * 0.17) / 0.95
                    let h = height * (seconds == nil ? 1 : 0.865 - 0.365 * cos(beat * .pi * 2))
                    let bar = CGRect(x: Double(index) * 4 - 11, y: -h / 2, width: 2, height: h)
                    context.fill(Path(roundedRect: bar, cornerRadius: 1), with: .color(color))
                }
            }
        }
    }
}
