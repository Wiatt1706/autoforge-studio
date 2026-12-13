// Validate the declared direct dependencies, even if Vite is already present.
const fs = require('node:fs')
const path = require('node:path')
const {createHash} = require('node:crypto')
const modules = path.resolve('node_modules')
const flag = path.join(modules, '.runfold-dependencies')
const manifest = JSON.parse(fs.readFileSync('package.json','utf8'))
const lock = fs.readFileSync('pnpm-lock.yaml', 'utf8').replace(/\r\n/g,'\n')
const deps = {...manifest.dependencies,...manifest.devDependencies}
const digest = createHash('sha256').update(JSON.stringify(deps)).update(lock).digest('hex')
const missing = []

for (const [name, range] of Object.entries(deps)) {
  try {
    const directory = path.join(modules, name)
    const pkg = JSON.parse(fs.readFileSync(path.join(directory,'package.json'),'utf8'))
    // This project currently uses numeric caret ranges. The frozen lockfile
    // remains authoritative on a dependency change.
    const match = /^(\^|~)?(\d+)\.(\d+)\.(\d+)$/.exec(range)
    if (match) {
      const [,op,...minimum] = match
      const [a,b,c] = minimum.map(Number)
      const [x,y,z] = pkg.version.split('.').map(Number)
      const compatible = x===a && (y>b || (y===b && z>=c)) &&
        (op==='^' && a>0 || y===b && (op==='~'||(op==='^' && b>0)||z===c))
      if (!compatible) throw Error()
    }
    if (!name.startsWith('@types/')) require.resolve(name, {paths:[process.cwd()]})
  } catch { missing.push(name) }
}
for (const file of ['vite/bin/vite.js','typescript/bin/tsc']) {
  if (!fs.existsSync(path.join(modules,file))) missing.push(file)
}
if (missing.length) {
  console.log('[Runfold] Missing or incompatible: ' + missing.join(', '))
  process.exitCode = 1
} else if (process.argv.includes('--installed')) {
  fs.writeFileSync(flag, digest)
} else if (fs.existsSync(flag) && fs.readFileSync(flag,'utf8')!==digest) {
  console.log('[Runfold] Dependency manifest changed')
  process.exitCode = 1
} else if (!fs.existsSync(flag)) {
  fs.writeFileSync(flag, digest)
}
