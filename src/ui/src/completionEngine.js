import { getCommandCompletions, getCommandDefinitionAtCaret, getCommandParameterHints, prepareProjectSymbols, warmCommandCatalog } from './commandCompletion.js'

// Also importable by Node tests; the browser worker only handles transport.
export function createCompletionEngine() {
  let catalog = null
  const scenes = new Map()
  return ({ type, payload = {} }) => {
    if (type === 'init') {
      catalog = payload.catalog
      warmCommandCatalog(catalog)
      return { ready: true }
    }
    if (type === 'scene') {
      const { client, blocks = [], entities = [], scoreboards = [], resources = {} } = payload
      scenes.set(client, { symbols: prepareProjectSymbols(blocks, entities, scoreboards), resources })
      return { ready: true }
    }
    if (type === 'release') { scenes.delete(payload.client); return null }
    if (type !== 'complete') throw new Error('未知补全任务')
    const { text, caret, selectionEnd = caret } = payload
    const options = { catalog, ...scenes.get(payload.client), selectionEnd }
    const definition = getCommandDefinitionAtCaret(text, caret, options)
    // Do not clone the full overload/enum registry back on each keystroke.
    const currentDefinition = definition && Object.fromEntries(['name', 'syntax', 'description', 'support', 'runtime_registered', 'permission'].map(key => [key, definition[key]]))
    return { currentDefinition, parameterHints: getCommandParameterHints(text, caret, options), candidates: getCommandCompletions(text, caret, options) }
  }
}
