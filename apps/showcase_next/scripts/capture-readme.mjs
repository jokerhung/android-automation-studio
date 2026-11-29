// Capture the running application. No mocked responses, task runs, or settings writes.
// Usage: node scripts/capture-readme.mjs [output-directory]
import { chromium } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
const base='http://localhost:8009';
const output=process.argv[2]?resolve(process.argv[2]):resolve(import.meta.dirname,'../../../docs/assets/screenshots');
await mkdir(output,{recursive:true});
const {devices}=await (await fetch(base+'/api/devices')).json();
// Physical phones can hold personal content: their live screens are never opened.
const physical=devices.filter(device=>!device.is_emulator).map(device=>device.serial);
const emulator=devices.find(device=>device.is_emulator&&device.state==='device'&&!device.is_busy)?.serial;
const isPhysical=url=>physical.some(serial=>decodeURIComponent(String(url)).includes(serial));
const browser=await chromium.launch({headless:true,...(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH?{executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH}:{})});

// Blur private content in this disposable browser only; never alter backend data.
const blurred={
 workspace:['.ws-task-copy','.ws-task-meta','.ws-session-header h2','.ws-session-header p','.execution-narrative p','.execution-action dd','.execution-action summary span','.execution-error','.ws-device-card h2','.ws-device-stage','.ws-device-controls span','.ws-note','.ws-plan','.ws-result'],
 'task-schedule':['article h3','article [role="region"]','article dd'],
 farm:['.farmRun textarea','.farmTileReason',...physical.flatMap(serial=>[`li[data-serial="${serial}"] .farmTileTitle small`,`li[data-serial="${serial}"] .farmTileScreen`])],
 tester:['.tpCrumbs a:not(:first-child)','.tpCrumbs [aria-current]','.tpCode','.tpClamp','input.tpPackage','.tpRunPanel select:has(> option[value=""]:not(:checked))','.tpLive'],
};

try {
 const context=await browser.newContext({viewport:{width:1440,height:960},deviceScaleFactor:1});
 // Preferences affect this disposable browser profile only.
 await context.addInitScript(serial=>{
  localStorage.setItem('artemis.ui.preferences.v1',JSON.stringify({version:1,language:'en',theme:'dark'}));
  if(serial) localStorage.setItem('aas.remote.device',serial);
  localStorage.setItem('aas.farm.pageSize','4');
 },emulator??'');
 await context.route('**/api/**',route=>{
  const request=route.request();
  const readOnly=['GET','HEAD','OPTIONS'].includes(request.method());
  return readOnly&&!(request.url().includes('/api/device-hub')&&isPhysical(request.url()))?route.continue():route.abort();
 });
 await context.routeWebSocket(url=>isPhysical(url),()=>{});

 // The Tester picture is the first suite of the first project.
 const first=async path=>(await (await fetch(base+path)).json());
 const [project]=(await first('/api/test-plan/projects')).projects;
 const suite=project?(await first(`/api/test-plan/projects/${project.id}/suites`)).suites[0]:undefined;

 const shots=[
  ['home','/','.homeComposer',1500],
  ['workspace','/workspace/','.ws-main',1500],
  ['remote','/remote/','.remoteLayout',8000],
  ['farm','/phone-farm/','.farmGrid',10000],
  ...(suite?[['tester',`/test-plan/?project=${project.id}&suite=${suite.id}`,'.tpRunPanel',3000]]:[]),
  ['task-schedule','/task-schedule/','main',1500],
 ];
 for(const [name,path,ready,settle] of shots) {
  const page=await context.newPage();
  await page.goto(base+path,{waitUntil:'domcontentloaded'});
  await page.locator(ready).waitFor();
  await page.waitForTimeout(settle);
  if(name==='workspace') await page.locator('.ws-task').first().waitFor({timeout:60000}).catch(()=>{});
  if(name==='workspace'&&await page.locator('.ws-task').count()){
   await page.locator('.ws-task').first().click();
   await page.locator('.execution-step').first().waitFor({timeout:10000}).catch(()=>{});
  }
  // What an emulator shows can reveal where its owner is (nearby places, addresses).
  if(name==='remote'||name==='farm') await page.addStyleTag({content:'.deviceLiveScreen{filter:blur(7px) !important;}'});
  const selectors=blurred[name]??[];
  if(selectors.length) await page.addStyleTag({content: selectors.join(',') + '{filter:blur(14px) !important; user-select:none !important;}'});
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({path:resolve(output,name+'.png'),fullPage:false,animations:'disabled'});
  console.log(`Captured ${name}`);
  await page.close();
 }
 await context.close();
} finally {await browser.close();}
