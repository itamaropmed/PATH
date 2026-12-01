export const ITERATIONS = 100000; // Cloudflare WebCrypto per-call limit.
export function hex(bytes: ArrayBuffer | Uint8Array) { return Array.from(new Uint8Array(bytes as ArrayBuffer),b=>b.toString(16).padStart(2,'0')).join(''); }
export function token() { return hex(crypto.getRandomValues(new Uint8Array(32))); }
export async function digest(value: string | ArrayBuffer) { return hex(await crypto.subtle.digest('SHA-256',typeof value==='string'?new TextEncoder().encode(value):value)); }
export async function passwordHash(password:string,salt:string) {
 const key=await crypto.subtle.importKey('raw',new TextEncoder().encode(password),'PBKDF2',false,['deriveBits']);
 // Six chained derivations: 600,000 SHA-256 iterations across platform-sized calls.
 let output=new TextEncoder().encode(salt);
 for(let i=0;i<6;i++) output=new Uint8Array(await crypto.subtle.deriveBits({name:'PBKDF2',salt:output,iterations:ITERATIONS,hash:'SHA-256'},key,256));
 return hex(output);
}
export function constantEqual(a:string,b:string) { let diff=a.length^b.length; for(let i=0;i<Math.max(a.length,b.length);i++)diff|=(a.charCodeAt(i)||0)^(b.charCodeAt(i)||0); return diff===0; }
export function validPassword(p:unknown):p is string { return typeof p==='string'&&p.length>=12&&p.length<=128; }
export function sameOrigin(request:Request) { const origin=request.headers.get('origin'); return origin===new URL(request.url).origin; }
export function safeEmail(value:unknown) { if(typeof value!=='string'||value.length>254) throw new Error('Enter a valid email.'); const email=value.trim().toLowerCase();if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email))throw new Error('Enter a valid email.');return email; }
