import type { EngineInterface } from 'claude-code'

import { runFudge } from './run'

// Parking: asks Fudge to end a conversation's Claude Code process, which frees its memory. Once the process has gone
// the conversation is still listed, shown as parked. Fudge does the checking, and says why when it won't.

type $ = EngineInterface

// `minimum`: the seconds the conversation must have been left alone; Fudge refuses a younger one.
function park($: $, conversation: string, minimum: number) {
  return runFudge($, ['--park', conversation, String(minimum)])
}

// By hand any age will do. No refresh follows: a list built now would still show the process.
export async function parkByHand($: $, conversation: string): Promise<void> {
  const ran = await park($, conversation, 0)
  $.ui.toast(ran?.exitCode === 0 ? 'Asked that conversation to close. It shows as parked once it has.' : ran?.stderr.trim() || "Fudge isn't installed.")
}
