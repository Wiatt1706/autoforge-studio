import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'

const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true }, server: { middlewareMode: true, hmr: false } })
const tree = await server.ssrLoadModule('/src/components/WorkflowEditor/stepTree.ts')
const { editorContext, prepareEdit, resolveStepNames } = await server.ssrLoadModule('/src/components/WorkflowEditor/editorCommands.ts')
await server.close()

const step = (id, type = 'wait') => ({ id, type, params: {}, children: [], else_children: [] })
const branch = { ...step('if', 'condition_if'), children: [step('a')], else_children: [step('b')] }
const steps = [branch, step('end')]

test('line numbers include waits and remain stable across folds', () => {
  const numbers = collapsedIds => tree.buildFlattenedFlowRows({
    steps, collapsedIds, expandedSubWfStepIds: new Set(), allWorkflows: [], currentWorkflowId: 'local',
  }).rows.filter(row => row.kind === 'step').map(row => row.lineNumber)
  assert.deepEqual(numbers(new Set()), [1, 2, 3, 4])
  assert.deepEqual(numbers(new Set(['if'])), [1, 4])
})

test('editing a nested step only copies the changed path', () => {
  const updated = tree.updateStepInTree(steps, 'b', item => ({ ...item, breakpoint: true }))
  assert.equal(updated[0].else_children[0].breakpoint, true)
  assert.equal(updated[0].children, branch.children)
  assert.equal(updated[1], steps[1])
  assert.equal(tree.updateStepInTree(steps, 'unknown', () => null), steps)
  assert.equal(branch.else_children[0].breakpoint, undefined)
})

test('draft insertion and replacement preserve branch boundaries', () => {
  const draft = [step('x'), step('y')]
  const inserted = tree.applyDraft(steps, draft, 'b', false)
  assert.deepEqual(inserted[0].else_children.map(s => s.id), ['b', 'x', 'y'])
  assert.equal(inserted[0].children, branch.children)
  assert.deepEqual(tree.applyDraft(steps, draft, 'if', true), [...draft, steps[1]])
  assert.throws(() => tree.applyDraft(steps, draft, 'unknown', true))
})

test('command context omits names, secrets, comments and parameters', () => {
  assert.deepEqual(editorContext(steps, 'b'), { types: ['condition_if', 'wait', 'wait', 'wait'], selected: 3 })
})

test('command targets stay anchored after moving and inserting steps', () => {
  const result = prepareEdit(steps, [['before', 4, 2], ['insertWait', 2, 250], ['break', 3]])
  assert.equal(result.steps[0].children[0].id, 'end')
  assert.equal(result.steps[0].children[2].params.ms, 250)
  assert.equal(result.steps[0].else_children[0].breakpoint, true)
  assert.equal(result.focus, 'b')
  assert.equal(result.folds.get('if'), false)
  assert.equal(steps[0].else_children[0].breakpoint, undefined)
})

test('invalid batches fail atomically and block moving into a descendant', () => {
  assert.throws(() => prepareEdit(steps, [['disable', 2], ['times', 3, 4]]))
  assert.throws(() => prepareEdit(steps, [['before', 1, 2]]))
  assert.throws(() => prepareEdit(steps, [['delete', 1], ['rename', 2, 'x']]))
  assert.equal(steps[0].children[0].enabled, undefined)
})

test('range deletes include descendants once and preserve following lines', () => {
  const result = prepareEdit(steps, [['delete', 1], ['delete', 2], ['delete', 3]])
  assert.equal(result.destructive, true)
  assert.equal(result.summary.length, 1)
  assert.deepEqual(result.steps, [steps[1]])
})

test('folding and querying leave history untouched', () => {
  assert.equal(prepareEdit(steps, [['collapseAll']]).folds.get('if'), true)
  assert.equal(prepareEdit(steps, [['listWaits']]).steps, steps)
  assert.equal(prepareEdit(steps, [['undo']]).history, 'undo')
})

test('quoted references resolve locally and ambiguous names request a line', () => {
  const named = [{ ...step('1'), name: '保存' }, { ...step('2'), name: '校验' }]
  assert.equal(resolveStepNames('定位「校验」', named), '定位第2行')
  assert.equal(resolveStepNames('把「保存」改名为「校验」', named), '把第1行改名为「校验」')
  assert.throws(() => resolveStepNames('禁用「保存」', [...named, { ...step('3'), name: '保存' }]))
  assert.throws(() => resolveStepNames('定位「不存在」', named))
})

test('inline fixed waits preserve timing and skip breakpoints and smart waits', () => {
  const wait = {...step('delay'), enabled:true, delay_before_ms:20, params:{ms:500,smart_wait:false}}
  const next = {...step('click','web_click'),enabled:true,delay_before_ms:30}
  const input = [{...branch,children:[wait,next]}]
  const [link] = tree.stepLinks(input,wait,100)
  assert.equal(link.focus,'click')
  const output = link.apply()
  assert.equal(output[0].children.length,1)
  assert.equal(output[0].children[0].delay_before_ms,650)
  assert.equal(input[0].children.length,2)
  assert.equal(tree.stepLinks([wait,{...next,breakpoint:true}],wait,100).length,0)
  const smart = {...wait,params:{ms:1000,smart_wait:true}}
  assert.equal(tree.stepLinks([smart,next],smart,0).length,0)
})

test('suggestions only fill blank targets in the same branch', () => {
  const ready = {...step('ready','web_wait'),enabled:true,params:{selector:'#name'}}
  const fill = {...step('fill','web_input'),enabled:true}
  assert.equal(tree.stepLinks([ready,fill],fill,0)[0].apply()[1].params.selector,'#name')
  assert.equal(tree.stepLinks([{...branch,children:[ready],else_children:[fill]}],fill,0).length,0)
  assert.equal(tree.stepLinks([ready,fill],{...fill,params:{selector:'#existing'}},0).length,0)
  const read = {...step('read','web_extract'),enabled:true,params:{save_to:'name'}}
  assert.equal(tree.stepLinks([read,fill],fill,0)[0].apply()[1].params.text,'{{name}}')
})

test('pool references follow the correct nested pool and ignore other branches', () => {
  const fill = step('fill','text_input')
  const inner = {...step('inner','loop'), enabled:true, params:{loop_mode:'data_pool',pool_name:'lines'}, children:[fill]}
  const outer = {...step('outer','loop'), enabled:true, params:{loop_mode:'data_pool',pool_name:'orders'}, children:[inner]}
  assert.equal(tree.poolBinding([outer], 'fill', {name:'orders'}), 'loops.0.row')
  assert.equal(tree.poolBinding([outer], 'fill', {name:'lines'}), 'row')
  const pop = {...step('pop','pool_pop'),enabled:true,params:{pool_name:'orders',save_to:'order'}}
  assert.equal(tree.poolBinding([{...branch, children:[pop],else_children:[fill]}], 'fill', {name:'orders'}), '')
  assert.equal(tree.poolBinding([pop,fill], 'fill', {name:'orders'}), 'order')
})
