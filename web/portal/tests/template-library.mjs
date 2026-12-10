import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
const library=JSON.parse(await readFile(new URL('../lib/template-library.json',import.meta.url),'utf8'));
assert.equal(library.length,76);
assert.equal(new Set(library.map(r=>r.id)).size,76);
assert.equal(new Set(library.map(r=>r.description)).size,76);
assert.equal(library.filter(r=>r.example_status!=='modeling_blueprint').length,22);
assert.equal(library.filter(r=>r.runner).length,15);
for(const row of library){
 assert.deepEqual(row.snippets.map(s=>s.id),['python','c','cpp','java','csharp']);
 assert.ok(row.variables.length&&row.constraints.length>=3&&row.warning&&row.data&&row.path);
 const bytes=await readFile(new URL('../public'+row.bundle,import.meta.url));
 assert.equal(createHash('sha256').update(bytes).digest('hex'),row.bundle_sha256,row.id);
 if(row.example_status==='modeling_blueprint')assert.match(row.snippets[0].code,/not_implemented/);
 for(const s of row.snippets)if(s.id!=='python')assert.match(s.mode,/Python runtime required/);
}
console.log('PASS: 76 distinct problem pages, 380 code tabs, 76 downloadable archive checksums; 22 runnable examples and 15 public runner entries kept distinct.');
