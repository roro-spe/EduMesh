export async function copyChatText(text: string) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text)
    return
  }

  const active = document.activeElement
  const input = document.createElement('textarea')
  input.value = text
  input.readOnly = true
  input.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none'
  document.body.append(input)
  try {
    input.select()
    if (!document.execCommand('copy')) throw new Error('Copy failed')
  } finally {
    input.remove()
    if (active instanceof HTMLElement) active.focus({ preventScroll: true })
  }
}
