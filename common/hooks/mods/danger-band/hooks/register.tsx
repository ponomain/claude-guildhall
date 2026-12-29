import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { Ask, Lang, Pending } from '../types'

// tool_use_id -> the call behind a question that is still unanswered
const pending = atom({ plugin: 'danger-band', key: 'pending' } as const, {})

// Russian once the person has written in Cyrillic, then for the rest of the session.
const lang = atom({ plugin: 'danger-band', key: 'lang' } as const, 'en')

const LABELS = {
  en: {
    title: 'Risky action',
    waiting: 'waiting',
    tool: 'Tool',
    command: 'Command',
    file: 'File',
    what: 'What it does (Claude says)',
    why: 'Why',
    more: 'more characters',
    switchedOn: 'The danger card is on.',
    switchedOff: 'The danger card is off. The guards still ask before risky actions.',
    usage: 'Use /danger-band on or /danger-band off.',
  },
  ru: {
    title: 'Опасное действие',
    waiting: 'ждёт ответа',
    tool: 'Инструмент',
    command: 'Команда',
    file: 'Файл',
    what: 'Что делает (по словам Claude)',
    why: 'Зачем',
    more: 'символов ещё',
    switchedOn: 'Карточка опасных действий включена.',
    switchedOff: 'Карточка выключена. Защиты по-прежнему спрашивают перед опасными действиями.',
    usage: 'Команды: /danger-band on, /danger-band off.',
  },
}

// The messages of github_guard and skill_guard. A phrase missing here stays in English.
const RU: [RegExp, string][] = [
  [/GitHub guard: /g, 'Защита GitHub: '],
  [/Skill guard: /g, 'Защита скиллов: '],
  [/; also: /g, '; а ещё: '],
  [/runs a file from a skill folder/g, 'запускается файл из папки скилла'],
  [/feeds a file from a skill folder to/g, 'файл из папки скилла передаётся программе'],
  [/installs a skill, which can bring scripts with it/g, 'ставится скилл, с ним могут прийти скрипты'],
  [/command mentions skills but could not be parsed/g, 'команда упоминает скиллы, но разобрать её не удалось'],
  [/\(current folder: /g, '(текущая папка: '],
  [/recursive delete \((.*?)\) of unknown target/g, 'рекурсивное удаление ($1), цель неизвестна'],
  [/recursive delete/g, 'рекурсивное удаление'],
  [/discards uncommitted changes, stashes or unmerged commits/g, 'теряются незакоммиченные изменения, stash или несмёрженные коммиты'],
  [/deletes data or infrastructure/g, 'удаляются данные или инфраструктура'],
  [/sends local data to another computer/g, 'локальные данные уходят на другой компьютер'],
  [/reads a file that usually holds passwords or keys/g, 'читается файл, где обычно лежат пароли или ключи'],
  [/adds or changes something that Windows starts by itself \(.*?\)/g, 'меняется автозапуск Windows'],
  [/weakens the antivirus or the firewall/g, 'ослабляется антивирус или брандмауэр'],
  [/installs a plugin, which can bring hooks, commands and MCP servers with it/g, 'ставится плагин, с ним могут прийти хуки, команды и MCP-серверы'],
  [/switches off or narrows the check that commands are explained/g, 'отключается или сужается проверка объяснений к командам'],
  [/shell redirect writes to Claude settings\/hooks\/guard\/workflow file/g, 'вывод команды пишется в файл настроек, хуков, защиты или workflow'],
  [/shell command touches Claude settings\/hooks\/guard\/workflow file/g, 'команда затрагивает файл настроек, хуков, защиты или workflow'],
  [/shell command changes .*?(?=;|$)/g, 'команда меняет файлы, которые загрузятся в следующих сессиях'],
  [/edit of Claude Code settings file/g, 'правка настроек Claude Code'],
  [/edit of global CLAUDE\.md/g, 'правка глобального CLAUDE.md'],
  [/edit in a hooks directory/g, 'правка в папке хуков'],
  [/edit of the GitHub guard's own files/g, 'правка файлов самой защиты'],
  [/edit of a GitHub workflow file/g, 'правка workflow GitHub'],
  [/edit of an agent, skill, command, .*? which later sessions load/g, 'правка агента, скилла, команды или файлов стека'],
  [/edit of an instruction file .*? can follow/g, 'правка файла инструкций'],
  [/edit of git hooks .*? such as commit/g, 'правка git hooks'],
  [/edit through a Claude settings, hooks or GitHub workflow folder/g, 'правка через папку настроек, хуков или workflow'],
  [/GitHub MCP write tool (\S+)/g, 'запись в GitHub инструментом $1'],
  [/ to GitHub API/g, ' в GitHub API'],
  [/\(GitHub write\)/g, '(запись в GitHub)'],
  [/command (could not be parsed|nesting too deep to inspect|too large to inspect)/g, 'команду не удалось проверить'],
  [/undecodable PowerShell -EncodedCommand/g, 'нечитаемая команда -EncodedCommand'],
  [/guard error/g, 'ошибка самой защиты'],
  [/,? needs your approval/g, ''],
]

// An interactive Svg keeps its CSS animation but has a fixed pixel size, so only
// the icon and the label are drawn in SVG and the card itself follows the window.
const ICON = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 44" width="44" height="44">
<style>
.ping{transform-origin:22px 22px;animation:ping 1.4s ease-out infinite}
@keyframes ping{0%{transform:scale(1);opacity:.8}100%{transform:scale(1.9);opacity:0}}
@media (prefers-reduced-motion:reduce){.ping{animation:none}}
</style>
<circle class="ping" cx="22" cy="22" r="11" fill="none" stroke="#FF6369" stroke-width="2"/>
<circle cx="22" cy="22" r="11" fill="#E5484D"/>
<rect x="20.5" y="15" width="3" height="9" rx="1.5" fill="#fff"/>
<circle cx="22" cy="28" r="1.8" fill="#fff"/>
</svg>`

const waitingPill = (label: string) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 104 24" width="104" height="24" font-family="system-ui, Segoe UI, sans-serif">
<style>
.dot{animation:blink 1.2s ease-in-out infinite}
@keyframes blink{50%{opacity:.25}}
@media (prefers-reduced-motion:reduce){.dot{animation:none}}
</style>
<rect width="104" height="24" rx="12" fill="#4A1E21"/>
<circle class="dot" cx="15" cy="12" r="3.5" fill="#FF6369"/>
<text x="26" y="16" fill="#FFC9CB" font-size="12">${label}</text>
</svg>`

const MAX_COMMAND = 500

// Control and direction characters could make the card read differently from the command.
const visible = (text: string) =>
  text.replace(/\s*\r?\n\s*/g, ' ⏎ ').replace(/[\p{Cc}\p{Cf}]/gu, ' ')

const shorten = (text: string, more: string) =>
  text.length > MAX_COMMAND
    ? `${text.slice(0, MAX_COMMAND)} … (+${text.length - MAX_COMMAND} ${more})`
    : text

const reasonText = (reason: string, to: Lang) => {
  const text = visible(reason.replace(/\u{1F534}\s*DANGER:\s*/gu, ''))

  return to === 'ru' ? RU.reduce((done, [from, into]) => done.replace(from, into), text) : text
}

// Descriptions come as "what | why"; one without the bar is all "what".
const parts = (about: string) => {
  const [what = '', ...rest] = about.split('|')

  return { what: visible(what.trim()), why: visible(rest.join('|').trim()) }
}

const word = (value: unknown) => (typeof value === 'string' ? value : '')

const without = (id: string) => (all: Pending) =>
  Object.fromEntries(Object.entries(all).filter(([key]) => key !== id))

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'danger-band',
      description: 'Turn the danger card on or off',
      argumentHint: '[on|off]',
      immediate: true,
    })

    return next(e)
  }).catch(($, e, next) => next(e))

  // Kept across sessions. It hides the card only: the guards ask either way.
  on('command.run', { command: 'danger-band' }, async ($, e) => {
    const wanted = e.args.trim().toLowerCase()
    const isSwitch = wanted === 'on' || wanted === 'off'

    if (isSwitch) {
      await $.store.set('isOff', wanted === 'off')
    }

    const labels = LABELS[await read($, lang)]
    const state = (await $.store.get('isOff')) === true ? labels.switchedOff : labels.switchedOn

    return { text: isSwitch ? state : `${state} ${labels.usage}` }
  })

  on('tool.check',async ($, e, next) => {
    const verdict = await next(e)
    const id = e.tool_use_id
    const reason = verdict.decision === 'ask' ? verdict.reason : undefined

    if (id !== undefined && reason?.includes('DANGER')) {
      const input = e.input as Record<string, unknown>
      const ask: Ask = {
        tool: e.tool,
        reason: reason.slice(0, 600),
        command: word(input.command),
        file: word(input.file_path) || word(input.notebook_path),
        about: word(input.description),
        loop: e.agentId ?? '',
      }

      await update($, pending, all => ({ ...all, [id]: ask }))
    }

    return verdict
  }).catch(($, e, next) => next(e))

  // tool.run starts once the person allowed the call; tool.call also ends on a refusal.
  on('tool.run', { tool: 'Bash' }, async ($, e, next) => {
    await update($, pending, without(e.tool_use_id ?? ''))

    return next(e)
  }).catch(($, e, next) => next(e))

  on('tool.run', { tool: 'PowerShell' }, async ($, e, next) => {
    await update($, pending, without(e.tool_use_id ?? ''))

    return next(e)
  }).catch(($, e, next) => next(e))

  on('tool.call', async ($, e, next) => {
    try {
      return await next(e)
    } finally {
      await update($, pending, without(e.tool_use_id ?? ''))
    }
  }).catch(($, e, next) => next(e))

  // A second clean-up after an interrupt: a turn that has ended has no waiting question.
  on('turn.complete', async ($, e, next) => {
    const loop = e.agentId ?? ''
    await update($, pending, all =>
      Object.fromEntries(Object.entries(all).filter(([, ask]) => ask.loop !== loop)))

    return next(e)
  }).catch(($, e, next) => next(e))

  // Also fires for a message queued while a question waits, so it leaves the card alone.
  on('prompt.submit', async ($, e, next) => {
    if (!e.isMeta && /[а-яё]/i.test(e.text)) {
      await update($, lang, () => 'ru' as const)
    }

    return next(e)
  }).catch(($, e, next) => next(e))

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const [ask] = Object.values(await read($, pending))

    if (e.surface !== 'desktop' || e.props.hasSurvey || ask === undefined) {
      return next(e)
    }

    if ((await $.store.get('isOff')) === true) {
      return next(e)
    }

    const language = await read($, lang)
    const labels = LABELS[language]
    const { what, why } = parts(ask.about)
    const [subject, target] = ask.command
      ? [labels.command, shorten(visible(ask.command), labels.more)]
      : ask.file
        ? [labels.file, visible(ask.file)]
        : [labels.tool, visible(ask.tool)]

    const { Box, Svg, Text } = $.ui.resolve(e)
    const row =(name: string, text: string, mono = false) => (
      <Box flexDirection="column">
        <Text color="#B9787B" size="caption">{name}</Text>
        <Text color="#FFE1E1" size="footnote" mono={mono}>{text}</Text>
      </Box>
    )

    return (
      <Box
        width="100%"
        flexDirection="row"
        alignItems="flex-start"
        gap={1}
        paddingX={1}
        borderStyle="round"
        borderColor="#8C2F33"
        backgroundColor="#2B1517"
      >
        <Svg source={ICON} alt={labels.title} width={44} height={44} isInteractive />
        <Box flexDirection="column" flexGrow={1} flexShrink={1} gap={1}>
          <Box flexDirection="column">
            <Text color="#FFE1E1" weight="semibold">{labels.title}</Text>
            <Text color="#D9A5A7" size="footnote">{reasonText(ask.reason, language)}</Text>
          </Box>
          {row(subject, target, true)}
          {what ? row(labels.what, what) : null}
          {why ? row(labels.why, why) : null}
        </Box>
        <Box flexShrink={0}>
          <Svg source={waitingPill(labels.waiting)} alt={labels.waiting} width={104} height={24} isInteractive />
        </Box>
      </Box>
    )
  })
}
