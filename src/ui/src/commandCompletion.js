// The hash-bound backend registry supplies commands and native parameter metadata.
const SELECTORS = ['@s', '@a', '@e', '@p', '@r', '@initiator']
const SELECTOR_KEYS = ['type', 'name', 'tag', 'family', 'r', 'rm', 'c', 'x', 'y', 'z', 'dx', 'dy', 'dz', 'm', 'l', 'lm', 'rx', 'rxm', 'ry', 'rym', 'scores', 'hasitem', 'haspermission', 'has_property']
const ENTITIES = ['zombie', 'armor_stand', 'cow', 'item', 'pig', 'skeleton', 'creeper', 'villager', 'player']
const BLOCKS = ['air', 'stone', 'dirt', 'glass', 'cobblestone', 'oak_planks', 'sand', 'water', 'lava', 'redstone_block', 'command_block', 'chain_command_block', 'repeating_command_block']
const EXECUTE_PARTS = ['as', 'at', 'positioned', 'if', 'unless', 'run']
const COORDINATES = ['~', '~1', '~-1', '^', '^1', '0', '64']
const RANGES = ['0', '1', '0..', '1..', '..0']
const overloadCache = new WeakMap()
const commandCache = new WeakMap()
const typeCache = new WeakMap()
const enumCache = new WeakMap()

function unquote(value) {
  if (value.startsWith('"')) {
    try { return JSON.parse(value) } catch { return value.slice(1) }
  }
  return value.startsWith("'") ? value.slice(1, value.endsWith("'") ? -1 : undefined) : value
}

function argument(value) {
  return /[\s"'\[\]{},=]/.test(value) ? JSON.stringify(value) : value
}

// Tolerant while typing: unmatched quotes/brackets remain one token.
export function tokenizeCommand(line, offset = 0) {
  const tokens = []
  let start = -1, quote = '', escaped = false, depth = 0
  for (let index = 0; index <= line.length; index++) {
    const char = line[index]
    if (index === line.length || (!quote && depth === 0 && /\s/.test(char))) {
      if (start >= 0) tokens.push({ text: line.slice(start, index), from: start + offset, to: index + offset })
      start = -1
      if (index === line.length) break
      continue
    }
    if (start < 0) start = index
    if (quote) {
      if (escaped) escaped = false
      else if (char === '\\') escaped = true
      else if (char === quote) quote = ''
    } else if (char === '"' || char === "'") quote = char
    else if ('[{('.includes(char)) depth++
    else if (']})'.includes(char)) depth = Math.max(0, depth - 1)
  }
  return tokens
}

function lineContext(text, caret, selectionEnd) {
  caret = Math.max(0, Math.min(text.length, caret))
  const start = text.lastIndexOf('\n', caret - 1) + 1
  const next = text.indexOf('\n', caret)
  const end = next < 0 ? text.length : next
  const line = text.slice(start, end)
  if (/^\s*#/.test(line) || selectionEnd > end) return null
  const tokens = tokenizeCommand(line, start)
  let index = tokens.findIndex(token => caret >= token.from && caret <= token.to)
  if (index < 0) {
    index = tokens.findIndex(token => token.from > caret)
    if (index < 0) index = tokens.length
    tokens.splice(index, 0, { text: '', from: caret, to: caret })
  }
  const token = tokens[index]
  if (selectionEnd > token.to) return null
  return { tokens, index, token, prefix: text.slice(token.from, caret), caret }
}

function commandName(tokens, index) {
  return tokens[index]?.text.replace(/^\//, '').toLowerCase() ?? ''
}

export function completionSupportLabel(support, runtimeRegistered) {
  if (runtimeRegistered === true) return '当前核心已注册'
  if (runtimeRegistered === false) return '条件注册分支'
  return { registered: '核心已注册', partial: '部分语法', simulated: '已仿真' }[support] ?? '执行未实现'
}

export function completionPermissionLabel(permission, permissionName) {
  if (!Number.isInteger(permission)) return ''
  return `权限 ${permission}${permissionName ? ` · ${permissionName}` : ''}`
}

function registeredCommands(catalog) {
  if (!catalog || typeof catalog !== 'object') return []
  const source = catalog.commands ?? []
  const cached = commandCache.get(catalog)
  if (cached?.source === source) return cached.value
  const value = source.filter(command => command.registered === true || ['registered', 'simulated', 'partial'].includes(command.support))
  commandCache.set(catalog, { source, value })
  return value
}

function parameterEnum(parameter, catalog) {
  const direct = parameter.enum_values ?? parameter.values ?? parameter.enumValues
  let list = direct
  const enumName = typeof parameter.enum === 'string' ? parameter.enum : parameter.enum_name
  if ((!Array.isArray(list) || !list.length) && enumName) {
    const entry = catalog?.enums?.[enumName]
    list = Array.isArray(entry) ? entry : entry?.values
  }
  if (Array.isArray(list) && list.length) {
    if (enumCache.has(list)) return enumCache.get(list)
    const values = list.every(item => typeof item === 'string') ? list : list.map(item => typeof item === 'string' ? item : item.value).filter(value => typeof value === 'string')
    enumCache.set(list, values)
    return values
  }
  return null
}

export function warmCommandCatalog(catalog) {
  for (const command of registeredCommands(catalog)) {
    for (const overload of nativeOverloads(command)) {
      for (const parameter of overload.parameters) parameterRole(parameter, catalog)
    }
  }
}

function parameterType(parameter) {
  if (typeCache.has(parameter)) return typeCache.get(parameter)
  const value = String(parameter.type ?? parameter.type_name ?? parameter.parser_type ?? '').toLowerCase().replace(/[^a-z0-9]/g, '')
  typeCache.set(parameter, value)
  return value
}

function parameterWidth(parameter) {
  const type = parameterType(parameter)
  if (['blockpos', 'blockposition', 'commandposition', 'commandpositionfloat', 'position', 'vec3', 'vector3', 'xyz'].includes(type)) return 3
  if (['vec2', 'vector2', 'position2d'].includes(type)) return 2
  return 1
}

function parameterRole(parameter, catalog, coordinateIndex = 0) {
  const type = parameterType(parameter)
  if (/^executechainedoption/.test(type) || /^ExecuteChainedOption/.test(parameter.enum_name ?? '')) return 'execute-chain'
  const enumeration = parameterEnum(parameter, catalog)
  if (enumeration) return enumeration
  const enumName = String(parameter.enum_name ?? '').toLowerCase()
  if (enumName === 'tool') return 'loot-tool'
  if (parameter.completion_values?.length) return parameter.completion_values
  if (enumName === 'camerapresets') return 'camera-preset'
  if (enumName === 'entityevents') return 'entity-event'
  if (enumName === 'scoreboardobjectives') return 'objective'
  if (enumName === 'tagvalues') return 'tag'
  const name = String(parameter.name ?? '').toLowerCase().replace(/[^a-z0-9]/g, '')
  if (parameterWidth(parameter) > 1 || ['coordinate', 'commandpositioncoordinate'].includes(type)) return 'coordinate'
  if (['bool', 'boolean'].includes(type)) return ['true', 'false']
  if (['selector', 'target', 'targetselector', 'actorselector', 'playerselector', 'commandselectoractor', 'commandselectorplayer'].includes(type)) return 'target'
  if (['scoreholder', 'wildcardcommandselectoractor', 'wildcardselector'].includes(type)) return 'holder'
  if (['rawtext', 'json', 'jsonvalue'].includes(type)) return 'rawtext'
  if (['messageroot', 'message', 'rawmessage'].includes(type)) return 'message'
  if (['command', 'nestedcommand', 'commandcontext'].includes(type)) return 'command'
  if (type === 'commandname') return 'command-name'
  if (type === 'filepath') return 'resource-path'
  if (['int', 'integer', 'int32', 'int64'].includes(type)) return ['0', '1', '10'].map(value => value + (parameter.suffix ?? ''))
  if (['float', 'double', 'number'].includes(type)) return ['0', '1', '0.5']
  if (['relativefloat', 'rotation', 'value'].includes(type)) return 'rotation'
  if (['wildcardint', 'wildcardinteger'].includes(type)) return ['*', '0', '1', '10']
  if (['integerrange', 'intrange'].includes(type)) return 'range'
  if (['entitytype', 'actordefinitionidentifier', 'actortype'].includes(type)) return 'entity'
  if (['item', 'itemtype', 'itemname', 'itemdefinition'].includes(type)) return 'item'
  if (['block', 'blocktype', 'blockname', 'blockdefinition'].includes(type)) return 'block'
  if (['blockstates', 'blockstate'].includes(type)) return 'blockstates'
  if (['biome', 'biomename'].includes(type)) return 'biome'
  if (type === 'features') return 'feature'
  if (type === 'featurerules') return 'feature-rule'
  if (['objective', 'scoreboardobjective'].includes(type) || /^(objective|objectivename|targetobjective|sourceobjective)$/.test(name)) return 'objective'
  if (['tag', 'tagname'].includes(type) || /^(tag|tagname)$/.test(name)) return 'tag'
  return null
}

function syntaxParameters(syntax) {
  if (typeof syntax !== 'string' || !syntax.trim()) return null
  const tail = syntax.trim().replace(/^\/?\S+\s*/, '')
  const parameters = []
  let previousEnd = -1
  for (const match of tail.matchAll(/<([^>]*)>|\[([^\]]*)\]|(\S+)/g)) {
    const descriptor = match[1] ?? match[2]
    if (descriptor === undefined) {
      if (parameters.length && match.index === previousEnd) parameters.at(-1).suffix = match[3]
      else parameters.push({ name: match[3], type: 'enum', enum_values: [match[3]], optional: false })
      previousEnd = match.index + match[0].length
      continue
    }
    previousEnd = match.index + match[0].length
    const colon = descriptor.indexOf(':')
    if (colon < 0) {
      parameters.push({ name: descriptor, type: 'enum', enum_values: descriptor.split('|'), optional: match[2] !== undefined })
      continue
    }
    const name = descriptor.slice(0, colon).trim(), type = descriptor.slice(colon + 1).trim()
    parameters.push({ name, type, optional: match[2] !== undefined })
  }
  return parameters
}

function nativeOverloads(entry) {
  if (!entry) return []
  const overloads = entry.runtime_overloads ?? entry.overloads ?? []
  const cached = overloadCache.get(entry)
  if (cached?.source === overloads) return cached.value
  const value = overloads.map(overload => {
    const parsed = syntaxParameters(overload.syntax ?? overload.runtime_syntax)
    if (!Array.isArray(overload.parameters)) return parsed ? { ...overload, parameters: parsed } : null
    if (!parsed) return overload
    if (parsed.length !== overload.parameters.length) return overload
    return { ...overload, parameters: overload.parameters.map((parameter, index) => ({ ...parsed[index], ...parameter, type: parameter.type ?? parsed[index].type, enum_values: parameter.enum_values?.length ? parameter.enum_values : parsed[index].enum_values })) }
  }).filter(overload => Array.isArray(overload?.parameters))
  overloadCache.set(entry, { source: overloads, value })
  return value
}

function acceptsParameter(parameter, token, catalog, coordinateIndex = 0) {
  if (parameter.suffix) {
    if (!token.toLowerCase().endsWith(parameter.suffix.toLowerCase())) return false
    token = token.slice(0, -parameter.suffix.length)
  }
  const enumeration = parameterEnum(parameter, catalog)
  if (enumeration) return enumeration.includes(unquote(token))
  const type = parameterType(parameter)
  if (parameterWidth(parameter) > 1 || parameterRole(parameter, catalog) === 'coordinate') return /^(?:[~^](?:[+-]?(?:\d+(?:\.\d*)?|\.\d+))?|[+-]?(?:\d+(?:\.\d*)?|\.\d+))$/.test(token)
  if (['int', 'integer', 'int32', 'int64'].includes(type)) return /^[+-]?\d+$/.test(token)
  if (['float', 'double', 'number'].includes(type)) return /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(token)
  if (['bool', 'boolean'].includes(type)) return ['true', 'false'].includes(token)
  if (parameterRole(parameter, catalog) === 'target' && /^[~^]/.test(token)) return false
  return Boolean(token)
}

function metadataRoles(tokens, current, catalog, start = 0, depth = 0) {
  if (depth > 128) return []
  if (current < start) return []
  const entry = registeredCommands(catalog).find(command => command.name === commandName(tokens, start))
  if (current === start) return [{ role: 'command', definition: entry }]
  const overloads = nativeOverloads(entry)
  if (!overloads?.length) return undefined
  const roles = []
  for (const overload of overloads) {
    const parameters = overload.parameters
    const visited = new Set()
    const visit = (parameterIndex, tokenIndex) => {
      const state = `${parameterIndex}:${tokenIndex}`
      if (visited.has(state)) return
      visited.add(state)
      if (parameterIndex >= parameters.length) return
      const parameter = parameters[parameterIndex]
      if (parameter.optional === true) visit(parameterIndex + 1, tokenIndex)
      const role = parameterRole(parameter, catalog)
      if (role === 'execute-chain') {
        const chained = [...tokens.slice(0, tokenIndex), { text: 'execute' }, ...tokens.slice(tokenIndex)]
        roles.push(...(metadataRoles(chained, current + 1, catalog, tokenIndex, depth + 1) ?? []).filter(Boolean))
        return
      }
      if (role === 'command') {
        const nested = metadataRoles(tokens, current, catalog, tokenIndex, depth + 1)
        const fallback = nested === undefined ? roleFor(tokens, current, tokenIndex, depth + 1) : null
        roles.push(...(nested ?? [fallback]).filter(Boolean))
        return
      }
      if (role === 'message') {
        if (current >= tokenIndex) roles.push({ role, parameter, syntax: overload.syntax, definition: entry })
        return
      }
      const width = parameterWidth(parameter)
      for (let component = 0; component < width; component++) {
        const index = tokenIndex + component
        if (index === current) {
          roles.push({ role, parameter, syntax: overload.syntax, component, definition: entry })
          return
        }
        if (index > current || !acceptsParameter(parameter, tokens[index]?.text ?? '', catalog, component)) return
      }
      visit(parameterIndex + 1, tokenIndex + width)
    }
    visit(0, start + 1)
  }
  return roles
}

export function getCommandParameterHints(text, caret, { catalog } = {}) {
  const context = lineContext(String(text ?? ''), caret, caret)
  if (!context) return []
  const seen = new Set()
  return (metadataRoles(context.tokens, context.index, catalog) ?? []).filter(item => item?.parameter).map(({ parameter, syntax, component }) => ({ name: parameter.name, type: parameter.type_name ?? parameter.type ?? parameter.enum_name ?? '', optional: parameter.optional === true, syntax, component })).filter(hint => {
    const key = `${hint.name}:${hint.type}:${hint.optional}:${hint.component}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

export function getCommandDefinitionAtCaret(text, caret, { catalog } = {}) {
  const context = lineContext(String(text ?? ''), caret, caret)
  if (!context) return null
  const active = (metadataRoles(context.tokens, context.index, catalog) ?? []).find(item => item?.definition)?.definition
  if (active) return active
  let tokens = context.tokens, current = context.index
  for (let depth = 0; depth < 12 && commandName(tokens, 0) === 'execute'; depth++) {
    const tail = executeTailIndex(tokens)
    if (tail < 0 || tail > current) break
    tokens = tokens.slice(tail)
    current -= tail
  }
  return registeredCommands(catalog).find(command => command.name === commandName(tokens, 0)) ?? null
}

function roleFor(tokens, current, start = 0, depth = 0) {
  if (depth > 12) return null
  if (current === start) return 'command'
  const name = commandName(tokens, start)
  const args = tokens.slice(start + 1).map(token => token.text)
  const arg = current - start
  const pick = (...roles) => roles[arg - 1] ?? null
  if (name === 'say' || name === 'me') return 'message'
  if (name === 'tell' || name === 'msg' || name === 'w') return arg === 1 ? 'target' : 'message'
  if (name === 'tellraw') return pick('target', 'rawtext')
  if (name === 'testfor' || name === 'kill') return pick('target')
  if (name === 'summon') return pick('entity', 'coordinate', 'coordinate', 'coordinate')
  if (name === 'setblock') return pick('coordinate', 'coordinate', 'coordinate', 'block', ['replace', 'keep'])
  if (name === 'fill') return pick('coordinate', 'coordinate', 'coordinate', 'coordinate', 'coordinate', 'coordinate', 'block', ['replace', 'keep'], args[7] === 'replace' ? 'block' : null)
  if (name === 'tp' || name === 'teleport') {
    if (arg === 1) return 'target-or-coordinate'
    const firstIsCoordinate = /^~|^[+-]?(?:\d|\.\d)/.test(args[0] ?? '')
    return arg <= (firstIsCoordinate ? 3 : 4) ? 'coordinate' : null
  }
  if (name === 'tag') return pick('target', ['add', 'remove', 'list'], ['add', 'remove'].includes(args[1]) ? 'tag' : null)
  if (name === 'weather') return pick(['clear', 'rain', 'thunder', 'query'])
  if (name === 'time') return pick(['set', 'add', 'query'], args[0] === 'query' ? ['daytime', 'gametime', 'day'] : args[0] === 'set' ? ['day', 'night', 'noon', 'midnight', 'sunrise', 'sunset', '0', '1000'] : args[0] === 'add' ? ['1', '20', '1000'] : null)
  if (name === 'scoreboard') {
    if (arg === 1) return ['objectives', 'players']
    if (args[0] === 'objectives') {
      if (arg === 2) return ['add', 'remove', 'list']
      if (arg === 3 && ['add', 'remove'].includes(args[1])) return 'objective'
      if (arg === 4 && args[1] === 'add') return ['dummy']
    }
    if (args[0] === 'players') {
      if (arg === 2) return ['set', 'add', 'remove', 'test', 'reset', 'list']
      if (arg === 3 && ['set', 'add', 'remove', 'test', 'reset', 'list'].includes(args[1])) return 'holder'
      if (arg === 4 && ['set', 'add', 'remove', 'test', 'reset'].includes(args[1])) return 'objective'
      if (arg === 5 && ['set', 'add', 'remove', 'test'].includes(args[1])) return ['0', '1', '10', ...(args[1] === 'test' ? ['*'] : [])]
      if (arg === 6 && args[1] === 'test') return ['*', '0', '1', '10']
    }
    return null
  }
  if (name !== 'execute') return null
  let at = start + 1
  while (at <= current) {
    if (at === current) return EXECUTE_PARTS
    const part = tokens[at]?.text
    if (part === 'run') return roleFor(tokens, current, at + 1, depth + 1)
    let roles
    if (part === 'as' || part === 'at') roles = ['target']
    else if (part === 'positioned') roles = ['coordinate', 'coordinate', 'coordinate']
    else if (part === 'if' || part === 'unless') {
      if (current === at + 1) return ['entity', 'block', 'score']
      const condition = tokens[at + 1]?.text
      if (condition === 'entity') roles = [null, 'target']
      else if (condition === 'block') roles = [null, 'coordinate', 'coordinate', 'coordinate', 'block']
      else if (condition === 'score') {
        const comparison = tokens[at + 4]?.text
        roles = [null, 'holder', 'objective', ['matches', '=', '>', '>=', '<', '<='], ...(comparison === 'matches' ? ['range'] : ['holder', 'objective'])]
      } else return null
    } else return null
    if (current <= at + roles.length) return roles[current - at - 1]
    at += roles.length + 1
  }
  return null
}

function executeTailIndex(tokens) {
  let at = 1
  while (at < tokens.length) {
    const part = tokens[at]?.text
    if (part === 'run') return at + 1
    if (['as', 'at', 'align', 'anchored', 'in'].includes(part)) at += 2
    else if (part === 'positioned') at += tokens[at + 1]?.text === 'as' ? 3 : 4
    else if (part === 'rotated') at += 3
    else if (part === 'facing') at += 4
    else if (part === 'if' || part === 'unless') {
      const condition = tokens[at + 1]?.text
      if (condition === 'entity') at += 3
      else if (condition === 'block') {
        at += 6
        if (/^(?:\[|[+-]?\d+$)/.test(tokens[at]?.text ?? '')) at++
      }
      else if (condition === 'blocks') at += 12
      else if (condition === 'score') {
        const comparison = tokens[at + 4]?.text
        if (comparison === 'matches') at += 6
        else if (['=', '>', '>=', '<', '<='].includes(comparison)) at += 7
        else return -1
      } else return -1
    } else return -1
  }
  return -1
}

export function collectProjectSymbols(blocks = [], entities = [], scoreboards = []) {
  const objectives = new Set(), tags = new Set(), holders = new Set()
  for (const block of blocks) {
    for (const line of String(block.command ?? '').split(/\r?\n/)) {
      if (/^\s*#/.test(line)) continue
      let tokens = tokenizeCommand(line)
      // Only inspect actual command tails, not words in a chat message.
      for (let depth = 0; depth < 13 && commandName(tokens, 0) === 'execute'; depth++) {
        const tail = executeTailIndex(tokens)
        if (tail < 0) break
        tokens = tokens.slice(tail)
      }
      const words = tokens.map(token => token.text)
      const name = commandName(tokens, 0)
      if (name === 'scoreboard' && words[1] === 'objectives' && words[2] === 'add' && words[3]) objectives.add(unquote(words[3]))
      if (name === 'scoreboard' && words[1] === 'players' && words[3] && !words[3].startsWith('@') && words[3] !== '*') holders.add(unquote(words[3]))
      if (name === 'tag' && ['add', 'remove'].includes(words[2]) && words[3]) tags.add(unquote(words[3]))
    }
  }
  for (const entity of entities) {
    for (const tag of entity.tags ?? []) tags.add(tag)
    if (entity.kind === 'player' && entity.name) holders.add(entity.name)
  }
  for (const scoreboard of scoreboards) {
    if (scoreboard.name) objectives.add(scoreboard.name)
    for (const entry of scoreboard.entries ?? []) if (entry.holder_type === 'fake_player' && entry.holder) holders.add(entry.holder)
  }
  return { objectives: [...objectives].filter(Boolean).sort(), tags: [...tags].filter(Boolean).sort(), holders: [...holders].filter(Boolean).sort() }
}

function segments(text, from, to, separator = ',') {
  const found = []
  let begin = from, quote = '', escaped = false, depth = 0
  for (let index = from; index <= to; index++) {
    const char = text[index]
    if (index === to || (!quote && depth === 0 && char === separator)) {
      found.push({ from: begin, to: index })
      begin = index + 1
      continue
    }
    if (quote) {
      if (escaped) escaped = false
      else if (char === '\\') escaped = true
      else if (char === quote) quote = ''
    } else if (char === '"' || char === "'") quote = char
    else if ('[{('.includes(char)) depth++
    else if (']})'.includes(char)) depth--
  }
  return found
}

function trimmedRange(text, from, to) {
  while (from < to && /\s/.test(text[from])) from++
  while (to > from && /\s/.test(text[to - 1])) to--
  return { from, to }
}

function objectFieldContext(text, range, caret) {
  const stack = []
  let quote = '', escaped = false
  for (let index = range.from; index < caret; index++) {
    const char = text[index]
    if (quote) {
      if (escaped) escaped = false
      else if (char === '\\') escaped = true
      else if (char === quote) quote = ''
    } else if (char === '"' || char === "'") quote = char
    else if (char === '{') stack.push(index)
    else if (char === '}') stack.pop()
  }
  const open = stack.at(-1)
  if (open === undefined) return null
  let close = range.to, depth = 1
  quote = ''; escaped = false
  for (let index = open + 1; index < range.to; index++) {
    const char = text[index]
    if (quote) {
      if (escaped) escaped = false
      else if (char === '\\') escaped = true
      else if (char === quote) quote = ''
    } else if (char === '"' || char === "'") quote = char
    else if (char === '{') depth++
    else if (char === '}' && --depth === 0) { close = index; break }
  }
  if (caret > close) return null
  const parts = segments(text, open + 1, close)
  const current = parts.find(item => caret >= item.from && caret <= item.to)
  if (!current) return null
  const segment = trimmedRange(text, current.from, current.to)
  const equals = text.indexOf('=', segment.from)
  const hasEquals = equals >= segment.from && equals < segment.to
  const used = new Set(parts.filter(item => item !== current).map(item => text.slice(item.from, item.to).split('=')[0].trim()))
  if (!hasEquals || caret <= equals) return { used, range: { from: segment.from, to: hasEquals ? equals : segment.to } }
  return { key: text.slice(segment.from, equals).trim(), used, range: trimmedRange(text, equals + 1, segment.to) }
}

function selectorCompletions(context, text, symbols) {
  const { token, caret } = context
  const open = text.indexOf('[', token.from)
  if (open < 0 || open >= caret || open > token.to) return null
  if (!/^@(?:[eaprs]|initiator)\[/.test(token.text)) return []
  const closed = token.text.endsWith(']') ? token.to - 1 : token.to
  if (caret > closed) return []
  const parts = segments(text, open + 1, closed)
  const currentSegment = parts.find(item => caret >= item.from && caret <= item.to)
  if (!currentSegment) return []
  const segment = trimmedRange(text, currentSegment.from, currentSegment.to)
  const equals = text.indexOf('=', segment.from)
  const hasEquals = equals >= segment.from && equals < segment.to
  if (!hasEquals || caret <= equals) {
    const used = new Set(parts.filter(item => item !== currentSegment).map(item => text.slice(item.from, item.to).split('=')[0].trim()))
    const range = { from: segment.from, to: hasEquals ? equals : segment.to }
    return values(SELECTOR_KEYS.filter(key => !used.has(key) || ['tag', 'type', 'name', 'family'].includes(key)), '选择器参数', range, { appendSpace: false, suffix: hasEquals ? '' : '=' })
  }
  const key = text.slice(segment.from, equals).trim()
  let range = trimmedRange(text, equals + 1, segment.to)
  const prefix = text.slice(range.from, caret)
  const invert = prefix.startsWith('!') ? '!' : ''
  const defaults = { appendSpace: false, prefix: invert }
  if (key === 'type') return idValues([...(symbols.identifiers?.entities ?? ENTITIES), ...symbols.entityTypes], '实体 ID', range, prefix, defaults)
  if (key === 'tag') return values(symbols.tags.map(argument), '工程标签', range, defaults)
  if (key === 'name') return values(symbols.names.map(argument), '工程实体名称', range, defaults)
  if (key === 'family') return values(symbols.identifiers?.entity_families ?? [], '资源实体族', range, defaults)
  if (key === 'm') return values(['survival', 'creative', 'adventure', 'spectator'], '游戏模式', range, defaults)
  if (key === 'hasitem' || key === 'haspermission') {
    const field = objectFieldContext(text, range, caret)
    if (!field) return !prefix ? values([key === 'hasitem' ? '{item=stone}' : '{movement=enabled}'], '选择器条件', range, { appendSpace: false }) : []
    if (field.key === undefined) {
      const keys = key === 'hasitem' ? ['item', 'data', 'quantity', 'location', 'slot'] : (symbols.enums?.permission?.values ?? ['movement'])
      return values(keys.filter(name => !field.used.has(name)), '条件字段', field.range, { appendSpace: false, suffix: text[field.range.to] === '=' ? '' : '=' })
    }
    if (key === 'haspermission') return values(['enabled', 'disabled'], '权限状态', field.range, { appendSpace: false })
    if (field.key === 'item') return idValues(symbols.identifiers?.items ?? [], '资源物品 ID', field.range, text.slice(field.range.from, caret), { appendSpace: false })
    if (field.key === 'location') return values(symbols.enums?.EntityEquipmentSlot?.values ?? ['slot.weapon.mainhand'], '物品栏槽位', field.range, { appendSpace: false })
    if (field.key === 'quantity' || field.key === 'slot') return values(RANGES, '整数范围', field.range, { appendSpace: false })
    if (field.key === 'data') return values(['0', '1'], '物品数据值', field.range, { appendSpace: false })
    return []
  }
  if (key === 'scores') {
    const brace = text.indexOf('{', equals + 1)
    if (brace < 0 || caret <= brace || brace >= segment.to) return []
    const end = text[segment.to - 1] === '}' ? segment.to - 1 : segment.to
    if (caret > end) return []
    const score = segments(text, brace + 1, end).find(item => caret >= item.from && caret <= item.to)
    if (!score) return []
    range = trimmedRange(text, score.from, score.to)
    const assign = text.indexOf('=', range.from)
    const hasAssign = assign >= range.from && assign < range.to
    if (!hasAssign || caret <= assign) return values(symbols.objectives.map(argument), '工程计分项', { from: range.from, to: hasAssign ? assign : range.to }, { appendSpace: false, suffix: hasAssign ? '' : '=' })
    range = trimmedRange(text, assign + 1, range.to)
    return values(RANGES, '分数范围', range, { appendSpace: false })
  }
  if (['r', 'rm'].includes(key)) return values(['0', '5', '16', '32', '64'], '半径', range, { appendSpace: false })
  if (key === 'c') return values(['1', '5', '10', '-1'], '数量', range, { appendSpace: false })
  if (['l', 'lm'].includes(key)) return values(['0', '1', '10', '30'], '经验等级', range, { appendSpace: false })
  if (['rx', 'rxm', 'ry', 'rym'].includes(key)) return values(['0', '90', '-90', '180', '-180'], '旋转角度', range, { appendSpace: false })
  if (['x', 'y', 'z', 'dx', 'dy', 'dz'].includes(key)) return values(['0', '1', '-1', '16', '64'], '坐标数值', range, { appendSpace: false })
  return []
}

function values(list, kind, range, { appendSpace = true, prefix = '', suffix = '' } = {}) {
  return list.map(value => ({ value: prefix + value + suffix, label: prefix + value + suffix, kind, appendSpace, ...range }))
}

function idValues(list, kind, range, typed, options) {
  const prefix = typed.replace(/^!/, '')
  const qualified = prefix.includes(':') || (prefix.length > 0 && 'minecraft:'.startsWith(prefix))
  const ids = [...new Set(list.map(value => value.includes(':') ? value : `minecraft:${value}`))]
  return values(ids.map(value => qualified || !value.startsWith('minecraft:') ? value : value.slice('minecraft:'.length)), kind, range, options)
}

function matches(item, text, caret) {
  const typed = text.slice(item.from, caret).trim().toLowerCase()
  const value = item.value.toLowerCase()
  const normalized = input => input.startsWith('!') ? '!' + unquote(input.slice(1)) : unquote(input)
  return value.startsWith(typed) || normalized(value).startsWith(normalized(typed))
}

/** Each suggestion carries an absolute replacement range and optional cursor offset. */
export function getCommandCompletions(text, caret, { catalog, blocks = [], entities = [], scoreboards = [], resources = {}, symbols: preparedSymbols, selectionEnd = caret, maxResults = 30 } = {}) {
  text = String(text ?? '')
  const context = lineContext(text, caret, selectionEnd)
  if (!context) return []
  const { tokens, index, token, prefix } = context
  const roles = metadataRoles(tokens, index, catalog) ?? [roleFor(tokens, index)].filter(Boolean)
  if (!roles.length) return []
  const symbols = preparedSymbols ?? prepareProjectSymbols(blocks, entities, scoreboards)
  symbols.identifiers = catalog?.identifiers
  symbols.enums = catalog?.enums
  const players = symbols.players
  const range = { from: token.from, to: token.to }
  const items = roles.flatMap(descriptor => {
    const role = descriptor && typeof descriptor === 'object' && !Array.isArray(descriptor) ? descriptor.role : descriptor
    if (['target', 'holder', 'target-or-coordinate', 'message'].includes(role) && prefix.startsWith('@') && token.text.includes('[')) {
      return selectorCompletions(context, text, symbols) ?? []
    }
    if (role === 'command' || role === 'command-name') {
      // Registration and Python implementation are separate backend facts.
      let commands = registeredCommands(catalog).map(command => ({ value: command.name, label: command.name, kind: '命令', support: command.support, registered: command.registered === true, runtimeRegistered: command.runtime_registered, permission: command.permission, permissionName: command.permission_name, canonicalName: command.canonical_name, description: command.description, syntax: command.syntax, appendSpace: true, ...range }))
      if (prefix.startsWith('/')) commands = commands.map(item => ({ ...item, from: item.from + 1 }))
      return commands
    }
    if (Array.isArray(role)) return values(role.map(value => /[\s"\\]/.test(value) ? JSON.stringify(value) : value), '子命令', range)
    if (role === 'target') return [...values(SELECTORS, '选择器', range), ...values(players.map(argument), '工程玩家', range)]
    if (role === 'holder') return [...values(SELECTORS, '选择器', range), ...values(symbols.holders.map(argument), '工程计分对象', range)]
    if (role === 'message') return prefix.startsWith('@') ? values(SELECTORS, '消息选择器', range) : []
    if (role === 'target-or-coordinate') return [...values(SELECTORS, '选择器', range), ...values(players.map(argument), '工程玩家', range), ...values(COORDINATES, '坐标', range)]
    if (role === 'coordinate') return values(COORDINATES, '坐标', range)
    if (role === 'resource-path') {
      const name = descriptor.definition?.canonical_name ?? descriptor.definition?.name
      const entries = name === 'place' ? resources.jigsaw_pools : resources.functions
      return values(Object.keys(entries ?? {}).map(argument), name === 'place' ? '拼图池' : '工程函数', range)
    }
    if (!role && ['structure', 'loot', 'bossbar'].includes(descriptor.definition?.name)) {
      const parameter = descriptor.parameter?.name
      const data = descriptor.definition.name === 'structure' && parameter === 'name' ? resources.structures : descriptor.definition.name === 'loot' && parameter === 'loot_table' ? resources.loot_tables : null
      if (data) return values(Object.keys(data).map(argument), '工程资源', range)
    }
    if (role === 'entity') return idValues([...(catalog?.identifiers?.summonable_entities ?? ENTITIES.filter(value => value !== 'player')), ...symbols.entityTypes.filter(value => value !== 'minecraft:player')], '实体 ID', range, prefix)
    if (role === 'block') return idValues(catalog?.identifiers?.blocks ?? BLOCKS, '资源方块 ID', range, prefix)
    if (role === 'item') return idValues(catalog?.identifiers?.items ?? [], '资源物品 ID', range, prefix)
    if (role === 'biome') return idValues(catalog?.identifiers?.biomes ?? [], '资源生物群系 ID', range, prefix)
    if (role === 'feature') return idValues(catalog?.identifiers?.features ?? [], '资源地物 ID', range, prefix)
    if (role === 'feature-rule') return idValues(catalog?.identifiers?.feature_rules ?? [], '资源地物规则 ID', range, prefix)
    if (role === 'camera-preset') return values(catalog?.identifiers?.camera_presets ?? [], '资源摄像机预设', range)
    if (role === 'entity-event') return values(catalog?.identifiers?.entity_events ?? [], '资源实体事件', range)
    if (role === 'loot-tool') return [...values(descriptor.parameter?.completion_values ?? ['mainhand', 'offhand'], '工具槽位', range), ...idValues(catalog?.identifiers?.items ?? [], '资源工具物品 ID', range, prefix)]
    if (role === 'blockstates' && (!prefix || prefix.startsWith('['))) return [{ value: '[]', label: '[]', kind: '方块状态', appendSpace: true, ...range }]
    if (role === 'rotation') return values(['~', '~1', '0', '90', '-90'], '旋转角度', range)
    if (role === 'objective') return values(symbols.objectives.map(argument), '工程计分项', range)
    if (role === 'tag') return values(symbols.tags.map(argument), '工程标签', range)
    if (role === 'range') return values(RANGES, '分数范围', range)
    if (role === 'rawtext' && (!prefix || prefix === '{')) {
      const value = '{"rawtext":[{"text":""}]}'
      return [{ value, label: value, kind: '文本 JSON', appendSpace: false, caretOffset: value.indexOf('""') + 1, ...range }]
    }
    return []
  })
  const seen = new Set()
  return items.filter(item => {
    const key = `${item.from}:${item.to}:${item.value}`
    if (seen.has(key) || !matches(item, text, caret)) return false
    seen.add(key)
    return true
  }).slice(0, maxResults).map(item => ({ ...item, id: `${item.from}-${item.to}-${item.value}` }))
}

export function prepareProjectSymbols(blocks = [], entities = [], scoreboards = []) {
  return { ...collectProjectSymbols(blocks, entities, scoreboards),
    names: [...new Set(entities.map(entity => entity.name).filter(Boolean))].sort(),
    entityTypes: [...new Set(entities.map(entity => entity.entity_type).filter(Boolean))],
    players: [...new Set(entities.filter(entity => entity.kind === 'player' && entity.name).map(entity => entity.name))].sort() }
}

export function applyCompletion(text, item) {
  const next = text[item.to]
  const suffix = item.appendSpace && (next === undefined || !/\s/.test(next)) ? ' ' : ''
  const value = item.value + suffix
  return { text: text.slice(0, item.from) + value + text.slice(item.to), caret: item.from + (item.caretOffset ?? value.length) }
}

// Only normalize slashes at command-line starts, never inside messages/URLs/JSON.
export function normalizeCommandPaste(text, linePrefix = '') {
  return String(text).replace(/\r\n?/g, '\n').split('\n').map((line, index) => (index > 0 || /^\s*$/.test(linePrefix)) ? line.replace(/^(\s*)\/(?=[A-Za-z])/, '$1') : line).join('\n')
}
