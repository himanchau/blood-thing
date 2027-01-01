// Custom draw hooks run inside the shared screen. Use the supplied clock so
// reduced motion and the lower idle frame rate apply automatically.
export function draw({ ctx, accent, time, width, height }) {
  const blink = Math.sin(time * 1.7) > 0.975
  ctx.fillStyle = accent
  for (const offset of [-42, 30]) {
    ctx.fillRect(
      width / 2 + offset + Math.sin(time) * 9,
      height / 2 - (blink ? 3 : 24),
      14,
      blink ? 6 : 48,
    )
  }
}
