import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

const BAND = {
  plugin: 'danger-band',
  component: 'AbovePrompt',
  surface: 'desktop',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: true,
    maxRows: 20,
    bodyColumns: 80,
    scroll: { offset: 0, bodyRows: 20 },
    view: {},
  },
} as const

const INPUT = { command: 'rm -rf build', description: 'удаляет папку сборки | нужна чистая сборка' }

const stage = (...[$, on]: Parameters<TestBody>) => {
  const shown = async (text: RegExp) => {
    const ui = await $.ui.mount({ ...BAND })
    const found = await ui.find({ type: 'Text', text })
    await ui.unmount()

    return found !== undefined
  }

  const kept = new Map<string, unknown>()
  on('store.get', (_, e) => ({ value: kept.get(e.key) }))
  on('store.set', (_, e) => {
    kept.set(e.key, e.value)

    return { value: undefined }
  })
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return <Text>engine</Text>
  })
  on('tool.check', () => ({
    decision: 'ask',
    reason: '🔴 DANGER: GitHub guard: recursive delete (rm build) needs your approval',
  }))
  on('tool.call', () => ({ result: {} }))
  on('prompt.submit', (_, e) => ({ text: e.text }))

  return shown
}

test('the band explains the call while a DANGER question waits', async ($, on) => {
  const shown = stage($, on)

  await $.tool.check({ tool: 'Bash', input: INPUT, tool_use_id: 'one' })
  expect(await shown(/^GitHub guard: recursive delete \(rm build\) needs your approval$/)).toBe(true)
  expect(await shown(/^rm -rf build$/)).toBe(true)
  expect(await shown(/^удаляет папку сборки$/)).toBe(true)
  expect(await shown(/^нужна чистая сборка$/)).toBe(true)

  await $.tool.call({ tool: 'Bash', command: 'rm -rf build', tool_use_id: 'one' })
  expect(await shown(/Risky action/)).toBe(false)

  await $.prompt.submit({ text: 'собери заново', wait: false, origin: { kind: 'composer' } })
  await $.tool.check({ tool: 'Bash', input: INPUT, tool_use_id: 'two' })
  expect(await shown(/^Защита GitHub: рекурсивное удаление \(rm build\)$/)).toBe(true)

  const run = (args: string) =>
    $.command.run({
      command: 'danger-band',
      args,
      origin: { kind: 'composer' },
      presentation: { isFullscreen: false, columns: 80 },
    })

  expect((await run('off')).text).toMatch(/Карточка выключена/)
  expect(await shown(/Опасное действие/)).toBe(false)
  await run('on')
  expect(await shown(/Опасное действие/)).toBe(true)
})

test('the card outlives a queued message and goes with its turn', async ($, on) => {
  const shown = stage($, on)
  on('turn.complete', (_, e) => ({ text: e.answer }))
  const end = (agentId?: string) =>
    $.turn.complete({ answer: '', durationMs: 1, isAborted: true, reason: 'aborted', turnId: 't', ...(agentId ? { agentId } : {}) })

  await $.tool.check({ tool: 'Bash', input: INPUT, tool_use_id: 'one' })
  await $.prompt.submit({ text: 'and then run the tests', wait: false, origin: { kind: 'composer' } })
  await end('another-loop')
  expect(await shown(/Risky action/)).toBe(true)

  await end()
  expect(await shown(/Risky action/)).toBe(false)
})
