// Optional UI regression test: Chrome --headless --disable-extensions --remote-debugging-port=9227.
// Run app.py on port 8765 first; requires Node 22+ and no npm packages.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
const root=path.dirname(fileURLToPath(import.meta.url));
const {parse}=createRequire(import.meta.url)('./ngc.js');
const base=process.env.PLATE_CAM_URL||'http://127.0.0.1:8765';
const port=process.env.STOCK_CDP_PORT||9227;
const tabs=await(await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws=new WebSocket(tabs.find(t=>t.type==='page').webSocketDebuggerUrl);
await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
let nextId=0;const pending=new Map(),errors=[];
ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.method==='Runtime.exceptionThrown')errors.push(JSON.stringify(m.params.exceptionDetails));if(m.id){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(Error(JSON.stringify(m.error))):p.resolve(m.result);}};
const call=(method,params={})=>new Promise((resolve,reject)=>{const id=++nextId;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}));});
const ev=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
const check=(v,s)=>{if(!v)throw Error(s);};const near=(a,b)=>check(Math.abs(a-b)<1e-5,`${a} != ${b}`);
const wait=async expression=>{for(let i=0;i<300;i++){if(await ev(expression))return;await new Promise(r=>setTimeout(r,100));}throw Error('Timeout: '+expression);};
const generate=async()=>{await ev('document.getElementById("build").click()');await wait('!!result||document.getElementById("status").className==="error"');const r=await ev('result');if(!r)throw Error(await ev('document.getElementById("status").textContent'));return r;};
try{
 await call('Runtime.enable');await call('Page.enable');await call('Page.bringToFront');await call('Emulation.setDeviceMetricsOverride',{width:1500,height:1700,deviceScaleFactor:1,mobile:false});await call('Page.navigate',{url:base});await wait('!!document.getElementById("stock_extra_x")');
 check(await ev('document.getElementById("stock_extra_x").value==="0.5"&&document.getElementById("stock_extra_y").value==="0.5"'),'Defaults must be half a total inch per axis');
 check(await ev('document.getElementById("material").value===""'),'Material must not have a default selection');
 await ev('document.getElementById("build").click()');check(await ev('document.getElementById("status").textContent.includes("Select a material")'),'Generation did not require a material');
 const {root:doc}=await call('DOM.getDocument'),{nodeId}=await call('DOM.querySelector',{nodeId:doc.nodeId,selector:'#file'});
 await call('DOM.setFileInputFiles',{nodeId,files:[path.join(root,'examples/TopPlate.step')]});await ev('document.getElementById("file").dispatchEvent(new Event("change"));document.getElementById("material").value="wood";document.getElementById("material").dispatchEvent(new Event("change"))');
 let r=await generate();near(r.plan.stock.x,252.7);near(r.plan.stock.y,303.75);
 await ev('document.getElementById("stock_extra_x").value="0.5";document.getElementById("stock_extra_y").value="0.25";document.getElementById("stock_extra_x").dispatchEvent(new Event("input"))');
 check(await ev('document.querySelectorAll("#exports a[download]").length===0'),'Stale downloads retained');
 r=await generate();near(r.plan.settings.stock_extra_x,12.7);near(r.plan.settings.stock_extra_y,6.35);near(r.plan.stock.x,252.7);near(r.plan.stock.y,297.4);
 check(await ev('document.getElementById("stock_extra_x").value==="0.5"&&document.getElementById("stock_extra_y").value==="0.25"'),'Display did not convert mm back to inches');
 let p=parse(Object.values(r.files)[0]);near(p.bounds.min[0],4.35);near(p.bounds.min[1],1.175);
 check(await ev('document.getElementById("stock").textContent==="9.949 × 11.709 in"'),'Stock preview is stale');
 await ev('document.getElementById("stock_extra_x").value="0";document.getElementById("stock_extra_y").value="0";document.getElementById("stock_extra_x").dispatchEvent(new Event("input"))');
 r=await generate();near(r.plan.stock.x,240);near(r.plan.stock.y,291.05);p=parse(Object.values(r.files)[0]);near(p.bounds.min[0],-2);near(p.bounds.min[1],-2);
 await ev('document.getElementById("stock_extra_x").value="";document.getElementById("stock_extra_x").dispatchEvent(new Event("input"));document.getElementById("build").click()');
 check(await ev('!result&&document.getElementById("status").className==="error"'),'Blank allowance silently became zero');
 await ev('document.getElementById("stock_extra_x").value="-0.25";document.getElementById("stock_extra_x").dispatchEvent(new Event("input"));document.getElementById("build").click()');await wait('document.getElementById("status").className==="error"');
 check(await ev('document.getElementById("status").textContent.includes("zero or positive")'),'Negative allowance accepted');
 await ev('document.getElementById("stock_extra_x").value="0.5";document.getElementById("stock_extra_y").value="0.25";document.getElementById("stock_extra_x").dispatchEvent(new Event("input"))');await generate();
 const screenshot=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});fs.writeFileSync(path.join(root,'output/stock-allowance-preview.png'),Buffer.from(screenshot.data,'base64'));
 // Feed defaults and independent edits must survive generation and material switches.
 near(await ev('Number(document.getElementById("bearing_diameter").value)'),14.3);
 await ev('document.getElementById("material").value="aluminum";document.getElementById("material").dispatchEvent(new Event("change"))');
 check(await ev('document.getElementById("contour_feed4").value==="300"&&document.getElementById("contour_feed5").value==="600"'),'Aluminum contour defaults incorrect');
 check(await ev('!document.getElementById("aluminumPasses").hidden&&document.getElementById("aluminum_passes4").value==="3"&&document.getElementById("aluminum_passes5").value==="2"'),'Aluminum pass controls or defaults incorrect');
 r=await generate();near(r.plan.settings.bore_feed4,1524);near(r.plan.settings.contour_feed4,300);near(r.plan.settings.contour_feed5,600);
 const feedScreenshot=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});fs.writeFileSync(path.join(root,'output/feed-controls-preview.png'),Buffer.from(feedScreenshot.data,'base64'));
 let four=Object.entries(r.files).find(([name])=>name.includes('_4mm_'))[1];
 let five=Object.entries(r.files).find(([name])=>name.includes('_5mm_'))[1];
 check(four.split('\nM0\n')[1].includes('F300'),'4 mm contour feed not emitted');
 check(five.includes('F600'),'5 mm contour feed not emitted');
 await ev('document.getElementById("bore_feed4").value="900";document.getElementById("contour_feed4").value="275";document.getElementById("contour_feed5").value="575";document.getElementById("bore_feed4").dispatchEvent(new Event("input"))');
 check(await ev('document.querySelectorAll("#exports a[download]").length===0'),'Feed changes retained stale downloads');
 r=await generate();near(r.plan.settings.bore_feed4,900);near(r.plan.settings.contour_feed4,275);near(r.plan.settings.contour_feed5,575);
 for(const material of ['wood','aluminum'])await ev(`document.getElementById("material").value=${JSON.stringify(material)};document.getElementById("material").dispatchEvent(new Event("change"))`);
 check(await ev('document.getElementById("bore_feed4").value==="900"&&document.getElementById("contour_feed4").value==="275"&&document.getElementById("contour_feed5").value==="575"'),'Material switch lost feed edits');
 await ev('document.getElementById("bore_feed4").value="0";document.getElementById("bore_feed4").dispatchEvent(new Event("input"));document.getElementById("build").click()');await wait('document.getElementById("status").className==="error"');
 check(await ev('document.getElementById("status").textContent.includes("positive")'),'Zero bore feed accepted');
 await ev('document.getElementById("material").value="wood";document.getElementById("material").dispatchEvent(new Event("change"))');
 // Restore original defaults for the next viewer visit.
 await ev('document.getElementById("stock_extra_x").value="1";document.getElementById("stock_extra_y").value="1";document.getElementById("stock_extra_x").dispatchEvent(new Event("input"))');await generate();
 check(errors.length===0,'JavaScript errors '+errors.join(', '));
 const report={defaults_preserved:true,independent_inches_converted_to_mm:true,stock_dimensions_updated:true,toolpath_coordinates_updated:true,zero_allowed:true,negative_rejected:true,blank_rejected:true,stale_downloads_cleared:true,bearing_target_updated:true,aluminum_feed_defaults:true,independent_feed_edits:true,material_feed_edits_retained:true,invalid_feed_rejected:true,javascript_errors:errors};
 fs.writeFileSync(path.join(root,'output/stock-browser-validation.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));
}finally{ws.close();}
