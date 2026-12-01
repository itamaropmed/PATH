import { env } from 'cloudflare:workers';
import { token, digest, passwordHash, constantEqual, validPassword, sameOrigin, safeEmail } from '../../../lib/security';
export const dynamic='force-dynamic';
const COOKIE='__Host-path-session';
const OWNER='itamar.zernitsky@gmail.com'; // Administration additionally requires dispatch-authenticated identity.
const now=()=>Math.floor(Date.now()/1000);
const db=()=>{if(!env.DB)throw new Error('Database unavailable');return env.DB;};
function json(body:unknown,status=200,extra:Record<string,string>={}){return Response.json(body,{status,headers:{'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',...extra}});}
function fail(message:string,status=400):never{throw Object.assign(new Error(message),{status});}
function str(value:unknown,max:number,required=true){if(typeof value!=='string'||value.length>max||(required&&!value.trim()))fail('Invalid or missing field.');return value.trim();}
function owner(r:Request){return r.headers.get('oai-authenticated-user-email')?.toLowerCase()===(env.PATH_ADMIN_EMAIL||OWNER).toLowerCase()&&!!r.headers.get('oai-authenticated-user-id');}
async function bytes(r:Request,max:number){
 if(Number(r.headers.get('content-length')||0)>max)fail('Request too large.',413);
 const reader=r.body?.getReader();if(!reader)return new ArrayBuffer(0);const chunks:Uint8Array[]=[];let count=0;
 while(true){const {done,value}=await reader.read();if(done)break;count+=value.length;if(count>max){await reader.cancel();fail('Request too large.',413);}chunks.push(value);}
 const result=new Uint8Array(count);let offset=0;for(const chunk of chunks){result.set(chunk,offset);offset+=chunk.length;}return result.buffer;
}
async function body(r:Request,max=65536){const raw=new TextDecoder().decode(await bytes(r,max));try{const value=JSON.parse(raw);if(!value||typeof value!=='object'||Array.isArray(value))fail('Expected a JSON object.');return value;}catch{fail('Expected a JSON object.');}}
async function limit(r:Request,scope:string,max:number){const identity=r.headers.get('cf-connecting-ip')||r.headers.get('oai-authenticated-user-id')||'local';const minute=Math.floor(now()/600);const key=await digest(scope+identity+minute);await db().prepare('INSERT INTO path_rate_limits(key,count,expires) VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1').bind(key,now()+600).run();const row:any=await db().prepare('SELECT count FROM path_rate_limits WHERE key=?').bind(key).first();if(row.count>max)fail('Too many attempts. Try again in ten minutes.',429);}
async function current(r:Request){const raw=r.headers.get('cookie')?.split(';').map(s=>s.trim()).find(s=>s.startsWith(COOKIE+'='))?.slice(COOKIE.length+1);if(!raw)return null;return db().prepare('SELECT u.id,u.email,u.name,u.organization FROM path_users u JOIN path_sessions s ON s.user_id=u.id WHERE s.hash=? AND s.expires>?').bind(await digest(raw),now()).first<any>();}
async function required(r:Request){const user=await current(r);if(!user)fail('Please sign in.',401);return user;}
async function admin(r:Request){if(!owner(r))fail('Administrator access required.',403);}
async function session(userId:string){const raw=token();await db().prepare('INSERT INTO path_sessions(hash,user_id,expires) VALUES (?,?,?)').bind(await digest(raw),userId,now()+604800).run();return `${COOKIE}=${raw}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=604800`;}
async function handle(r:Request){const p=new URL(r.url).pathname.slice(4);const method=r.method;
 if(method!=='GET'&&!sameOrigin(r))fail('Same-origin requests only.',403);
 if(p==='/me'&&method==='GET')return json({user:await current(r),owner:owner(r),platformEmail:r.headers.get('oai-authenticated-user-email')});
 if(p==='/auth/register'&&method==='POST'){
  await limit(r,'register',5);const b=await body(r);const email=safeEmail(b.email);if(!validPassword(b.password))fail('Use a password of 12–128 characters.');
  const platform=r.headers.get('oai-authenticated-user-email');if(platform&&platform.toLowerCase()!==email)fail('Use the email of your signed-in account.');
  const id=crypto.randomUUID(),salt=token(),hash=await passwordHash(b.password,salt);
  try{await db().prepare('INSERT INTO path_users(id,email,name,organization,salt,password_hash,created) VALUES (?,?,?,?,?,?,?)').bind(id,email,str(b.name,120),str(b.organization,180),salt,hash,now()).run();}catch{fail('An account could not be created. Try signing in or requesting access recovery.',409);}
  return json({ok:true},201,{'Set-Cookie':await session(id)});
 }
 if(p==='/auth/login'&&method==='POST'){
  await limit(r,'login',10);const b=await body(r);const email=safeEmail(b.email);if(typeof b.password!=='string'||b.password.length>128)fail('Invalid email or password.',401);
  const u:any=await db().prepare('SELECT id,salt,password_hash FROM path_users WHERE email=?').bind(email).first();const hash=await passwordHash(b.password,u?.salt||'nonexistent-account-timing-padding');if(!u||!constantEqual(hash,u.password_hash))fail('Invalid email or password.',401);return json({ok:true},200,{'Set-Cookie':await session(u.id)});
 }
 if(p==='/auth/logout'&&method==='POST'){const raw=r.headers.get('cookie')?.split(';').map(s=>s.trim()).find(s=>s.startsWith(COOKIE+'='))?.slice(COOKIE.length+1);if(raw)await db().prepare('DELETE FROM path_sessions WHERE hash=?').bind(await digest(raw)).run();return json({ok:true},200,{'Set-Cookie':`${COOKIE}=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0`});}
 if(p==='/auth/recovery'&&method==='POST'){await limit(r,'recovery',5);const b=await body(r);await db().prepare('UPDATE path_users SET reset_requested=? WHERE email=?').bind(now(),safeEmail(b.email)).run();return json({ok:true,message:'If the account exists, the administrator will see your recovery request.'});}
 if(p==='/auth/reset'&&method==='POST'){
  await limit(r,'reset',5);const b=await body(r);if(!validPassword(b.password))fail('Use 12–128 characters.');const hash=await digest(str(b.token,128));const t:any=await db().prepare('DELETE FROM path_reset_tokens WHERE hash=? AND expires>? RETURNING user_id').bind(hash,now()).first();if(!t)fail('Reset link is invalid or expired.');const salt=token();await db().batch([db().prepare('UPDATE path_users SET salt=?,password_hash=?,reset_requested=NULL WHERE id=?').bind(salt,await passwordHash(b.password,salt),t.user_id),db().prepare('DELETE FROM path_sessions WHERE user_id=?').bind(t.user_id)]);return json({ok:true,message:'Password changed. Sign in again.'});
 }
 if(p==='/requests'&&method==='POST'){await limit(r,'request',10);const u=await required(r),b=await body(r);if(!['trial','academic','business'].includes(b.kind))fail('Choose a license type.');const id=crypto.randomUUID();await db().prepare("INSERT INTO path_license_requests(id,user_id,kind,use_case,machine,status,note,created,updated) VALUES (?,?,?,?,?,'pending','',?,?)").bind(id,u.id,b.kind,str(b.useCase,4000),str(b.machine||'',500,false),now(),now()).run();return json({id},201);}
 if(p==='/requests'&&method==='GET'){const u=await required(r);const rows=await db().prepare('SELECT r.*,l.id AS file_id,l.checksum,l.bytes,l.issued FROM path_license_requests r LEFT JOIN path_license_files l ON l.request_id=r.id AND l.revoked IS NULL WHERE r.user_id=? ORDER BY r.created DESC').bind(u.id).all();return json({requests:rows.results});}
 if(p.startsWith('/licenses/')&&method==='GET'){const u=await required(r);const f:any=await db().prepare('SELECT * FROM path_license_files WHERE id=? AND user_id=? AND revoked IS NULL').bind(p.split('/')[2],u.id).first();if(!f)fail('License not found.',404);const object=await env.BUCKET?.get(f.object_key);if(!object)fail('File unavailable.',404);return new Response(object.body,{headers:{'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="path-license.dat"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}});}
 if(p==='/admin/requests'&&method==='GET'){await admin(r);const rows=await db().prepare('SELECT r.*,u.email,u.name,u.organization,l.id AS file_id FROM path_license_requests r JOIN path_users u ON u.id=r.user_id LEFT JOIN path_license_files l ON l.request_id=r.id AND l.revoked IS NULL ORDER BY r.created DESC').all();const recovery=await db().prepare('SELECT id,email,name,reset_requested FROM path_users WHERE reset_requested IS NOT NULL').all();return json({requests:rows.results,recovery:recovery.results});}
 if(p==='/admin/reset'&&method==='POST'){await admin(r);const b=await body(r),raw=token();const u:any=await db().prepare('SELECT id FROM path_users WHERE id=? AND reset_requested IS NOT NULL').bind(str(b.userId,60)).first();if(!u)fail('Recovery request not found.',404);await db().batch([db().prepare('DELETE FROM path_reset_tokens WHERE user_id=?').bind(u.id),db().prepare('INSERT INTO path_reset_tokens(hash,user_id,expires) VALUES (?,?,?)').bind(await digest(raw),u.id,now()+1800)]);return json({url:new URL('/account?reset='+raw,r.url).href,expiresIn:1800});}
 if(p.startsWith('/admin/requests/')&&method==='POST'){
  await admin(r);const id=p.split('/')[3];const request:any=await db().prepare('SELECT * FROM path_license_requests WHERE id=?').bind(id).first();if(!request)fail('Request not found.',404);
  if(p.endsWith('/issue')){
   if(!env.BUCKET)fail('File storage unavailable.',503);if(Number(r.headers.get('content-length')||0)>262144)fail('License file too large.',413);const fileBytes=await bytes(r,262144);if(!fileBytes.byteLength||fileBytes.byteLength>262144)fail('Choose a nonempty .dat file up to 256 KiB.');if(r.headers.get('x-filename')?.toLowerCase().endsWith('.dat')!==true)fail('A .dat file is required.');
   const fileId=crypto.randomUUID(),key='licenses/'+fileId,checksum=await digest(fileBytes);await env.BUCKET.put(key,fileBytes,{httpMetadata:{contentType:'application/octet-stream'}});
   try{await db().batch([db().prepare('UPDATE path_license_files SET revoked=? WHERE request_id=? AND revoked IS NULL').bind(now(),id),db().prepare('INSERT INTO path_license_files(id,request_id,user_id,object_key,checksum,bytes,issued) VALUES (?,?,?,?,?,?,?)').bind(fileId,id,request.user_id,key,checksum,fileBytes.byteLength,now()),db().prepare("UPDATE path_license_requests SET status='approved',note='License issued',updated=? WHERE id=?").bind(now(),id)]);}catch(e){await env.BUCKET.delete(key);throw e;}return json({ok:true,checksum});
  }
  const b=await body(r);if(!['denied','pending','revoked'].includes(b.status))fail('Invalid status.');await db().batch([db().prepare('UPDATE path_license_requests SET status=?,note=?,updated=? WHERE id=?').bind(b.status,str(b.note||'',1000,false),now(),id),db().prepare('UPDATE path_license_files SET revoked=? WHERE request_id=? AND revoked IS NULL').bind(now(),id)]);return json({ok:true});
 }
 fail('Not found.',404);
}
async function route(r:Request){try{return await handle(r);}catch(e:any){if(!e.status)console.error('PATH portal request failed:',e.name);return json({error:e.status?e.message:'The request could not be completed.'},e.status||500);}}
export const GET=route;export const POST=route;
