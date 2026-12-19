import {execFileSync} from 'node:child_process'
import {readFileSync, readdirSync, writeFileSync} from 'node:fs'
import {resolve, basename} from 'node:path'

const root = resolve('.')
const paths = execFileSync('npm', ['ls', '--omit=dev', '--all', '--parseable'], {encoding: 'utf8'})
  .split('\n').filter(p => p && resolve(p) !== root)
const notices = []
for (const path of [...new Set(paths)].sort()) {
  const pkg = JSON.parse(readFileSync(resolve(path, 'package.json'), 'utf8'))
  const files = readdirSync(path).filter(f => /^(licen[cs]e|copying|notice)(\.(txt|md|markdown))?$/i.test(f))
  const text = files.map(f => `--- ${basename(f)} ---\n${readFileSync(resolve(path, f), 'utf8')}`).join('\n')
  notices.push(`${pkg.name}@${pkg.version} (${pkg.license || 'see package metadata'})\n${text || 'No top-level license text in installed package.'}`)
}
writeFileSync('dist/third-party-notices.txt', notices.join('\n\n') + '\n')
