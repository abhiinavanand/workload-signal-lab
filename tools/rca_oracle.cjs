// Read-only adapter to the separately installed research engine.
const fs = require('fs')
const path = require('path')
const root = path.resolve(process.argv[2])
const Engine = require(path.join(root, 'harness/lib/rcaEngine.js'))
const input = JSON.parse(fs.readFileSync(0, 'utf8'))
const engine = new Engine()
const result = input.trials.map(frames => {
  const variants = engine.analyzeAllVariants({frames, baseline: input.baseline, topology: input.topology})
  return Object.fromEntries(Object.entries(variants).filter(([name]) => name !== 'random')
    .map(([name, v]) => [name, {scores: v.scores || {}, candidates: v.candidates || []}]))
})
process.stdout.write(JSON.stringify(result))
