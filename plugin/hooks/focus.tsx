import type { ClientModule } from 'claude-code'

// Drawn in the band of every Claude session, and draws nothing: it tells the hooks module whether the terminal
// window this session is drawn in has the focus. Claude Code calls it again whenever that changes (see front.ts).
const Focus: ClientModule = (_props, surface) => {
  surface.post({ focused: surface.isWindowFocused })
  return surface.elements.Box({})
}

export default Focus
