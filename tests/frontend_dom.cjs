/* Real Web Component events -> actual HA bridge/client -> HTTP API -> SQLite.
 * jsdom supplies a DOM, not visual layout, HA Core or a real iPhone browser. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const readline = require('node:readline');
const { JSDOM } = require('jsdom');
const root = path.resolve(__dirname, '..');
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'ff040-dom-'));
let processRef, url, dom, card, checks = [], serial=0, pending=new Map();
async function start() {
  processRef = spawn(process.env.FF_TEST_PYTHON || 'python3', ['-B',path.join(__dirname,'dom_server.py'),data], { cwd:root, stdio:['pipe','pipe','pipe'] });
  let errors = '';
  processRef.stderr.on('data', c => {errors += c;});
  url = await new Promise((resolve,reject) => {
    const timer=setTimeout(()=>reject(new Error('Harness startup timeout: '+errors)),20000);
    const lines=readline.createInterface({input:processRef.stdout});
    lines.on('line',line=>{try{const value=JSON.parse(line);if(value.url){clearTimeout(timer);resolve(value.url);}else if(value.rpc){const p=pending.get(value.rpc);pending.delete(value.rpc);value.error?p.reject(new Error(value.error.message)):p.resolve(value.result);}}catch(e){reject(e);}});
    processRef.once('exit',code=>{clearTimeout(timer);reject(new Error('Harness exit '+code+': '+errors));});
  });
}
async function stop(){ if(processRef && processRef.exitCode===null){processRef.kill('SIGTERM');await once(processRef,'exit');} }
async function ws(msg,role='admin') {
  // IPC carries only HA messages, never a backend secret;
  // the real HA Client and authenticated API communicate over TCP inside Python.
  return new Promise((resolve,reject)=>{const rpc=++serial;pending.set(rpc,{resolve,reject});processRef.stdin.write(JSON.stringify({rpc,msg,role})+'\n');});
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn){for(let n=0;n<150;n++){if(fn())return;await wait(20);}throw Error('DOM state timeout: '+(card?.error||''));}
async function click(selector){const e=card.shadowRoot.querySelector(selector);assert.ok(e,selector);e.click();await until(()=>!card.busy);await wait(50);}
function snapshot(name){
  const dir=path.join(root,'docs/DOM_BELEGE');fs.mkdirSync(dir,{recursive:true});
  const source='<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Synthetischer DOM-Beleg '+name+'</title><body><p style="font:16px sans-serif">SYNTHETISCHER DOM-BELEG · kein Screenshot und keine reale HA-Instanz</p><familienfreizeit-card><template shadowrootmode="open">'+card.shadowRoot.innerHTML+'</template></familienfreizeit-card></body></html>';
  fs.writeFileSync(path.join(dir,name+'.html'),source);
}
function checkpoint(name){checks.push(name);console.log('PASS '+name);}
async function main(){
  await start();
  dom=new JSDOM('<!doctype html><html lang="de"><body></body></html>',{url:'https://ha.synthetic.invalid',runScripts:'outside-only',pretendToBeVisual:true});
  // jsdom has no native modal top layer. Supply only open/close semantics.
  dom.window.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
  dom.window.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new dom.window.Event('close'));};
  dom.window.confirm=()=>true;
  dom.window.eval(fs.readFileSync(path.join(root,'custom_components/familienfreizeit/frontend/familienfreizeit.js'),'utf8'));
  card=dom.window.document.createElement('familienfreizeit-card');card.setConfig({view:'full',entry_id:'harness-entry'});
  dom.window.document.body.append(card);card.hass={user:{is_admin:true},callWS:ws};
  await until(()=>card.week && !card.busy);
  assert.equal(card.week.items.length,3);assert.equal(card.shadowRoot.querySelectorAll('article.tip').length,3);
  snapshot('01_Vollansicht');checkpoint('Fixture HTML → Parser → SQLite → Ranking → echte Karte (3 Angebote)');
  const id=card.week.items[0].id;
  await click(`[data-action="bookmark"][data-id="${id}"]`);
  assert.equal((await ws({method:'GET',path:'/item-details/'+id})).user.saved,true);
  await click(`[data-action="detail"][data-id="${id}"]`);
  await until(()=>card.dialog?.open);assert.ok(card.dialog.textContent.includes('Familienkosten'));
  snapshot('02_Details');checkpoint('Detaildialog mit Quellen, Anfahrt und offenen Preisen');
  const form=card.dialog.querySelector('form[data-form="visit"]');form.querySelector('[name="note"]').value='SYNTHETISCHER DOM-Besuch';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await until(()=>!card.busy && card.modal?.user?.visits?.length===1);
  await click('[data-action="star"][data-stars="4"]');assert.equal(card.modal.user.visits[0].stars,4);
  await click('[data-action="star"][data-stars="5"]');assert.equal(card.modal.user.visits[0].stars,5);
  await click('[data-action="remove-rating"]');assert.equal(card.modal.user.visits[0].stars,null);
  await click('[data-action="star"][data-stars="4"]');checkpoint('Kartenaktionen: Favorit, Besuch, Notiz, Sterne ändern/entfernen');
  await click('[data-action="close"]');
  await click('[data-action="mode"][data-mode="adults"]');assert.equal(card.week.mode,'adults');
  checkpoint('Begleitung wechseln ohne Quellenabruf');
  card.setConfig({view:'compact'});await card.load();assert.equal(card.shadowRoot.querySelectorAll('article.tip').length,3);
  snapshot('03_Kompakt');checkpoint('Kompakte Ansicht: Highlight und zwei weitere Tipps');
  card.setConfig({view:'sources'});await card.loadSources();
  const sourceForm=card.shadowRoot.querySelector('form[data-form="source"]');
  sourceForm.querySelector('[name="title"]').value='SYNTHETISCHE DOM-Quelle';sourceForm.querySelector('[name="url"]').value='https://example.org/dom-source';
  sourceForm.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await until(()=>!card.busy && card.sources.some(s=>s.title==='SYNTHETISCHE DOM-Quelle'));
  snapshot('04_Quellen');const source=card.sources.find(s=>s.title==='SYNTHETISCHE DOM-Quelle');
  await click(`[data-action="source-toggle"][data-id="${source.id}"]`);assert.equal(card.sources.find(s=>s.id===source.id).enabled,false);
  await click(`[data-action="source-delete"][data-id="${source.id}"]`);assert.ok(!card.sources.some(s=>s.id===source.id));
  checkpoint('Admin-Quellenansicht: hinzufügen, pausieren, löschen');
  await assert.rejects(()=>ws({method:'GET',path:'/sources'},'user'),/Adminrechte/);
  const previousWS=card._hass.callWS;card._hass.callWS=async()=>{throw new Error('SYNTHETISCHER Pi-Ausfall');};await card.load();assert.ok(card.error.includes('Pi-Ausfall'));card._hass.callWS=previousWS;
  checkpoint('Unberechtigter Quellenzugriff verweigert; Pi-Ausfall sichtbar');
  card.remove();await stop();await start();
  const after=await ws({method:'GET',path:'/item-details/'+id});assert.equal(after.user.visits[0].stars,4);assert.equal(after.user.visits[0].note,'SYNTHETISCHER DOM-Besuch');assert.equal(after.user.saved,true);
  checkpoint('Echter Backendprozess-Neustart: Besuch, Notiz, Favorit und 4 Sterne erhalten');
  fs.writeFileSync(path.join(root,'docs/DOM_TESTNACHWEIS.json'),JSON.stringify({mode:'SYNTHETIC_DOM_E2E',checked_at:new Date().toISOString(),checks,limitations:['jsdom: kein visueller Browser-/iPhone-Test','HA-Harness: kein gestarteter HA Core','OSRM-Antworten synthetisch; keine live gemessenen Fahrzeiten']},null,2)+'\n');
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{card?.remove();dom?.window.close();await stop();fs.rmSync(data,{recursive:true,force:true});});
