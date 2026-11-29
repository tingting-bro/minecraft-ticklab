import { createCompletionEngine } from './completionEngine.js'
const handle = createCompletionEngine()
self.onmessage = ({ data: { id, type, payload } }) => {
  try { self.postMessage({ id, result: handle({ type, payload }) }) }
  catch (error) { self.postMessage({ id, error: error.message || String(error) }) }
}
