import { expect, it } from 'vitest'
import { retryHeldVibePaste, isReadyVibeComposer, vibeComposerHasDraft } from './vibe-held-paste'

const top = '────────────── fixture · auto approve ─'
const bottom = '──────────────────────────────────────'
const footer = '← sessions · C:\\fixture   ctx 0/400k'
const prompt = `${'a'.repeat(4207)}\n🦀`
const chip = '> [Pasted 4210 characters]'
const frame = (...rows: string[]) => ['old text', top, ...rows, bottom, footer]

it('attributes a Windows paste to the current framed Vibe composer without submitting unrelated input', async () => {
  async function submit(rows: readonly string[], cursor: string, afterConfirm = cursor) {
    let currentCursor = cursor
    let polls = 0
    return retryHeldVibePaste(prompt, {
      settled: async () => ++polls > 6,
      refresh: async () => {},
      lines: () => rows,
      cursor: () => currentCursor,
      mayWrite: () => true,
      confirmForeground: async () => {
        currentCursor = afterConfirm
        return true
      },
      submit: () => true
    })
  }
  expect(await submit(frame(chip), chip)).toBe(1)
  expect(await submit(frame(chip), chip, '> edited during confirmation')).toBe(0)
  for (const [screen, cursor] of [
    [frame('> [Pasted 40 characters]'), '> [Pasted 40 characters]'],
    [frame(`${chip} user edit`), `${chip} user edit`],
    [frame(chip, 'another draft line'), chip],
    [frame(chip), '>'],
    [[chip, ...frame('>')], chip],
    [['■ Compacting conversation history...', ...frame(chip)], chip],
    [['⡇ Generating… (12s Esc/Ctrl+C to interrupt)', ...frame(chip)], chip],
    [[top, chip, bottom, 'Approve execution?'], chip]
  ] as const) {
    expect(await submit(screen, cursor)).toBe(0)
  }
})

it('distinguishes a live empty prompt from a single-line or wrapped draft before delivering mail', () => {
  expect(isReadyVibeComposer(frame('>'))).toBe(true)
  expect(vibeComposerHasDraft(frame('>'))).toBe(false)
  expect(vibeComposerHasDraft(frame('> unfinished draft'))).toBe(true)
  expect(vibeComposerHasDraft(frame('>', 'second line'))).toBe(true)
  expect(vibeComposerHasDraft(['> shell text', bottom, footer])).toBe(false)
  expect(isReadyVibeComposer(frame('> unfinished draft'))).toBe(false)
})
