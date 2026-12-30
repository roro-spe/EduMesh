import { computed, onActivated, onDeactivated, onMounted, onUnmounted, ref } from 'vue'

export function useChatViewport() {
  const chatRoot = ref<HTMLElement>()
  const keyboardHeight = ref<number>()
  const viewportStyle = computed(() => keyboardHeight.value === undefined
    ? undefined
    : { '--chat-available-height': `${keyboardHeight.value}px` })

  function update() {
    const viewport = window.visualViewport
    const root = chatRoot.value
    if (!viewport || !root || viewport.scale !== 1 || window.innerHeight - viewport.height < 100) {
      keyboardHeight.value = undefined
      return
    }
    keyboardHeight.value = Math.max(0, Math.floor(viewport.height + viewport.offsetTop - root.getBoundingClientRect().top))
  }

  function connect() {
    window.visualViewport?.addEventListener('resize', update)
    window.visualViewport?.addEventListener('scroll', update)
    update()
  }

  function disconnect() {
    window.visualViewport?.removeEventListener('resize', update)
    window.visualViewport?.removeEventListener('scroll', update)
    keyboardHeight.value = undefined
  }

  onMounted(connect)
  onActivated(connect)
  onDeactivated(disconnect)
  onUnmounted(disconnect)

  return { chatRoot, viewportStyle }
}
