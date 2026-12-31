import {test} from 'node:test'
import assert from 'node:assert/strict'
import {space,storageDate,diskUsage,backupSlots} from './storage-utils.js'

test('binary capacities distinguish an empty directory from missing measurements',()=>{
  assert.equal(space(0),'0 B')
  assert.equal(space(1024),'1 KiB')
  assert.equal(space(193064116224),'179.8 GiB')
  assert.equal(space(undefined),'—')
  assert.equal(space(-1),'—')
  assert.equal(diskUsage({free:25,total:200}),87.5)
  assert.equal(diskUsage({total:0,free:0}),null)
  assert.equal(diskUsage({free:0,total:1024}),100)
})
test('snapshot dates use local time for ISO, epoch seconds and milliseconds',()=>{
  const d=new Date(2026,11,31,15,5,34)
  for(const value of [d.toISOString(), d.getTime(),d.getTime()/1000]){
    assert.equal(storageDate(value),'2026-12-31 15:05:34')
  }
  assert.equal(storageDate('bad'),'—')
})
test('slot labels always follow snapshot identity rather than array order',()=>{
  const a={slot:'latest',id:'current'}
  const b={slot:'rollback',id:'previous'}
  assert.deepEqual(backupSlots([b,a]).map(s=>s.entry),[a,b])
  assert.deepEqual(backupSlots([b]).map(s=>s.entry),[undefined,b])
  assert.deepEqual(backupSlots([]).map(s=>s.entry),[undefined,undefined])
})

import {cleanupGroups,cleanupSummary,setCleanupSelection,linkedFiles,pageSize} from './storage-utils.js'

test('the cleanup list starts empty, only sends selected ids, and links pairs inside their own category',()=>{
  const files=Array.from({length:pageSize+1},(_,i)=>({id:'f'+i,path:'cache/'+i,bytes:42}))
  files[0].pair='example'
  files[pageSize].pair='example'
  const rows=cleanupGroups({token:'once',groups:[
    {id:'frames',files},
    {id:'other',files:[{id:'other',path:'other/f',bytes:3,pair:'example'}]}
  ]})
  const empty=new Set()
  const initial=cleanupSummary(rows,empty)
  assert.equal(initial.ids.length,0)
  assert.equal(initial.bytes,42*files.length+3)
  const picked=setCleanupSelection(empty,linkedFiles(rows[0],files[0]),true)
  assert.equal(empty.size,0)
  const pair=cleanupSummary(rows,picked)
  assert.deepEqual(pair.ids,['f0','f'+pageSize])
  assert.equal(pair.pickedBytes,84)
  const cleared=setCleanupSelection(picked,linkedFiles(rows[0],files[pageSize]),false)
  assert.equal(cleared.size,0)
  const all=setCleanupSelection(picked,files,true)
  assert.equal(cleanupSummary(rows,all).ids.length,files.length)
  assert.equal(cleanupSummary([],all).ids.length,0)
})
test('empty categories are safe and invalid scan responses cannot be confirmed',()=>{
  const f={path:'preview.tmp',id:'random',bytes:42}
  const scan=files=>({groups:[{id:'x',files}],token:'token'})
  assert.deepEqual(cleanupGroups(scan([])),[{id:'x',files:[],bytes:0}])
  for(const data of [null,{},scan(null),scan([f,f]),scan([f,{...f,id:'new',bytes:-1}]),{...scan([f]),token:''}]){
    assert.throws(()=>cleanupGroups(data))
  }
})
