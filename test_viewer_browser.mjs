// Run against Chrome launched with --headless --remote-debugging-port=9226.
// Requires Node 22+ for built-in WebSocket. No npm dependencies.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
const root=path.dirname(fileURLToPath(import.meta.url));
const port=process.env.VIEWER_CDP_PORT||9226;
const tabs=await(await fetch(`http://127.0.0.1:${port}/json`)).json();
const ws=new WebSocket(tabs.find(t=>t.type==='page').webSocketDebuggerUrl);
await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
let counter=0;const pending=new Map(),errors=[];
ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.text);if(m.id){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(Error(JSON.stringify(m.error))):p.resolve(m.result);}};
const call=(method,params={})=>new Promise((resolve,reject)=>{const id=++counter;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}));});
const ev=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
const check=(v,s)=>{if(!v)throw Error(s);};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const wait=async condition=>{for(let i=0;i<200;i++){if(await ev(condition))return;await sleep(100);}throw Error('Timeout: '+condition);};
try{
 await call('Runtime.enable');await call('Page.enable');await call('Page.bringToFront');await call('Emulation.setDeviceMetricsOverride',{width:1500,height:1200,deviceScaleFactor:1,mobile:false});
 await call('Page.navigate',{url:pathToFileURL(path.join(root,'output/viewer.html')).href});await wait('typeof model!=="undefined"&&!!model&&!!document.getElementById("playTop")');
 check(await ev('selection().points?.length>1&&!document.getElementById("playTop").disabled'),'Viewer must start at a visible tool position');
 const initial=await ev('progress');await ev('document.getElementById("playTop").click()');await wait(`progress>${initial+2}`);
 check(await ev('playing&&document.getElementById("play").textContent.includes("Pause")&&document.getElementById("playTop").textContent.includes("Pause")'),'Playback buttons disagree');
 await ev('document.getElementById("line").focus();document.getElementById("line").value="200";document.getElementById("line").dispatchEvent(new Event("input"))');await sleep(300);
 check(await ev('!playing&&document.getElementById("line").value==="200"'),'Typing was overwritten or failed to pause');
 await ev('document.getElementById("line").blur();repaint()');
 check(await ev('document.getElementById("line").value==="200"'),'Repainting overwrote the pending Go target');
 await ev('window.scrollTo(0,0);document.getElementById("go").click()');
 check(await ev('selection().line===200&&document.querySelector(".code-row.selected").dataset.line==="200"'),'Go did not select requested line');
 check(await ev('document.getElementById("jumpMessage").textContent.includes("200")'),'Go has no visible feedback');
 check(await ev('window.scrollY===0'),'Following source scrolled the whole page');
 await ev('camera.panX=10000;repaint();document.getElementById("line").value="200";document.getElementById("go").click()');
 check(await ev('(()=>{const q=projector(selection().points.at(-1));return q[0]>30&&q[0]<width-30&&q[1]>30&&q[1]<height-30;})()'),'Go left the tool off screen');
 const before=await ev('progress');await ev('document.getElementById("line").value="99999999";document.getElementById("go").click()');
 check(await ev(`progress===${before}&&document.getElementById("jumpMessage").textContent.includes("Enter a file line")`),'Invalid Go target should show an error, not jump to the end');
 await ev('jump(100.5);document.getElementById("playTop").click()');await wait('progress>101&&progress%1>.1&&progress%1<.9');await ev('document.getElementById("playTop").click()');
 const paused=await ev('({progress,point:positionAt(selection(),progress%1||(!playing&&atRecordEnd?1:0))})');await sleep(150);
 check(await ev(`progress===${paused.progress}&&!playing`),'Pause changed the cursor');
 const expected=await ev('positionAt(selection(),progress%1)');check(expected.every((v,i)=>Math.abs(v-paused.point[i])<1e-8),'Pause jumped to the end of a move');
 await ev('(()=>{const i=model.records.findIndex(r=>r.kind==="pause");jump(i-.2);document.getElementById("speed").value="120";document.getElementById("playTop").click();})()');await wait('!playing&&selection().kind==="pause"');
 await ev('document.getElementById("playTop").click()');await wait('progress>model.records.findIndex(r=>r.kind==="pause")+1');await ev('stop()');
 check(await ev('trailThrough===Math.floor(progress)-1'),'Completed path trail did not advance');
 // Test actual Fusion N words when available, otherwise a portable numbered fixture.
 const fusion='/Users/rkothakota/Downloads/CNC/TopPlate_4mm.ngc';
 const code=fs.existsSync(fusion)?fs.readFileSync(fusion,'utf8'):'N10 G21 G90\nN20 G0 X0 Y0 Z5\nN400 G1 X10 Y10 Z-1 F100\nM30';
 await ev(`load("Numbered program.ngc",${JSON.stringify(code)})`);
 await ev('document.getElementById("line").value="N400";document.getElementById("line").dispatchEvent(new Event("input"));document.getElementById("go").click()');
 check(await ev('/^N400\\b/.test(model.lines[selection().line-1])'),'N400 was not resolved to its actual file line');
 await ev('document.getElementById("line").value="N99999999";document.getElementById("go").click()');check(await ev('document.getElementById("jumpMessage").textContent.includes("was not found")'),'Missing N block has no feedback');
 await ev('document.getElementById("samples").value=Object.keys(initialFiles)[0];document.getElementById("samples").dispatchEvent(new Event("change"));jump(model.records.findIndex(r=>r.kind==="pause")+2)');
 const png=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});fs.writeFileSync(path.join(root,'output/viewer-preview.png'),Buffer.from(png.data,'base64'));
 check(errors.length===0,'JavaScript errors: '+errors.join(', '));
 const report={visible_initial_tool:true,top_play_button:true,line_input_preserved:true,go_to_file_line:true,go_to_N_block:true,offscreen_target_recentered:true,invalid_line_feedback:true,code_scroll_keeps_view_visible:true,pause_keeps_tool_position:true,m0_pause_resume:true,completed_motion_trail:true,javascript_errors:errors};
 fs.writeFileSync(path.join(root,'output/viewer-controls-validation.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));
}finally{ws.close();}
