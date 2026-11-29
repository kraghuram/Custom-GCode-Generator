/* Numeric LinuxCNC milling-path reader. Does not execute G-code or contact a CNC. */
(function(root) {
  'use strict';
  const TAU = Math.PI * 2, axes = ['X','Y','Z'];
  const planes = {17:[0,1,2,'I','J'],18:[2,0,1,'K','I'],19:[1,2,0,'J','K']};
  const distance = (a,b) => Math.hypot(...a.map((v,i)=>v-b[i]));
  const known = p => p.every(Number.isFinite);
  function parse(text) {
    const lines = text.replace(/\r/g,'').split('\n');
    if (text.length > 12000000 || lines.length > 250000) throw Error('File exceeds viewer size limit.');
    let position=[null,null,null], scale=null, absolute=true, arcAbsolute=false;
    let plane=17, motion=0, feed=null, frame=54, moved=false, commentDepth=0, pointCount=0, adjusted=false;
    const records=[], warnings=[], bounds={min:[Infinity,Infinity,Infinity],max:[-Infinity,-Infinity,-Infinity]};
    let omitted=0, machineMoves=0, toolChanges=0;
    const fail=(line,msg)=>{throw Error(`Line ${line}: ${msg}`);};
    function add(record) {
      records.push(record);
      if(record.points) for(const p of record.points) {
        pointCount++;
        if(pointCount>1000000) fail(record.line,'Path exceeds one million display points.');
        for(let a=0;a<3;a++){bounds.min[a]=Math.min(bounds.min[a],p[a]);bounds.max[a]=Math.max(bounds.max[a],p[a]);}
      }
    }
    function sweep(start,end,cw,full) {
      let angle=(end-start)%TAU;
      if(cw){if(angle>=-1e-10)angle-=TAU;}else if(angle<=1e-10)angle+=TAU;
      return full ? (cw?-TAU:TAU) : angle;
    }
    for(let row=0;row<lines.length;row++) {
      const line=row+1; let code='',comments='';
      for(const ch of lines[row]) {
        if(ch==='('){commentDepth++;continue;}
        if(ch===')'){if(!commentDepth)fail(line,'Unmatched comment terminator.');commentDepth--;continue;}
        if(commentDepth){comments+=ch;continue;}
        if(ch===';')break;
        code+=ch;
      }
      comments=comments.toUpperCase();
      if(/^(?:PART |BORE |2D CONTOUR )/.test(comments))adjusted=false;
      if(comments.includes('ADJUSTED OPENING '))adjusted=true;
      code=code.toUpperCase().replace(/\s/g,'');
      if(!code || code==='%')continue;
      if(/[\[\]#]/.test(code)||/^O/.test(code))fail(line,'Expressions, parameters and subprograms are not supported.');
      if(code.startsWith('/'))fail(line,'Optional block-delete lines require controller settings and are not supported.');
      const pairs=[...code.matchAll(/([A-Z])([+-]?(?:\d+(?:\.\d*)?|\.\d+))/g)];
      if(pairs.map(p=>p[0]).join('')!==code)fail(line,'Unsupported or malformed G-code syntax.');
      const words={}; const gs=[], ms=[];
      for(const [,letter,value] of pairs) {
        const n=Number(value);
        if(!Number.isFinite(n))fail(line,'Non-finite number.');
        if(letter==='G')gs.push(n);
        else if(letter==='M')ms.push(n);
        else {
          if(!'NXYZIJKRFPQSTH'.includes(letter))fail(line,`Unsupported ${letter} word.`);
          if(letter in words)fail(line,`Repeated ${letter} word.`);
          words[letter]=n;
        }
      }
      for(const group of [[0,1,2,3,80],[17,18,19],[20,21],[90,91],[90.1,91.1],[61,61.1,64],[54,55,56,57,58,59]])
        if(gs.filter(g=>group.includes(g)).length>1)fail(line,'Conflicting modal commands in one block.');
      let machine=false, dwell=false;
      for(const g of gs) {
        if([0,1,2,3].includes(g))motion=g;
        else if(g===20)scale=25.4;
        else if(g===21)scale=1;
        else if(g===90)absolute=true;
        else if(g===91)absolute=false;
        else if(g===90.1)arcAbsolute=true;
        else if(g===91.1)arcAbsolute=false;
        else if([17,18,19].includes(g))plane=g;
        else if(g===53)machine=true;
        else if(g===4)dwell=true;
        else if(g>=54&&g<=59&&Number.isInteger(g)){
          if(moved&&g!==frame)fail(line,'Multiple work offsets cannot be combined without machine configuration.');
          frame=g;
        }
        else if(g===80)motion=null;
        else if(g===49){if(moved)position[2]=null;}
        else if([40,43,61,61.1,64,94,97].includes(g)) { /* no geometric change in this subset */ }
        else fail(line,`G${g} is not supported; no partial toolpath is displayed.`);
      }
      if('F' in words){if(!scale)fail(line,'Set G20 or G21 before a feed value.');feed=words.F*scale;if(!Number.isFinite(feed))fail(line,'Feed is outside the display range.');}
      for(const m of ms)if(![0,1,2,3,4,5,6,7,8,9,30,48,49].includes(m))fail(line,`M${m} is not supported.`);
      if(ms.includes(6)) {
        if(axes.some(a=>a in words))fail(line,'Combined tool change and axis move is unsupported.');
        add({line,kind:'tool',points:null,tool:words.T??null});
        position=[null,null,null];toolChanges++;
      }
      const hasAxes=axes.some(a=>a in words);
      const hasArc=(motion===2||motion===3)&&['I','J','K','R'].some(a=>a in words);
      if(machine) {
        if(!absolute||![0,1].includes(motion))fail(line,'G53 requires an absolute G0/G1 move.');
        for(let a=0;a<3;a++)if(axes[a] in words)position[a]=null;
        add({line,kind:'machine',points:null});machineMoves++;
      } else if(dwell) {
        if(hasAxes)fail(line,'Axes on dwell block are unsupported.');
        add({line,kind:'dwell',points:known(position)?[position.slice()]:null});
      } else if(hasAxes||hasArc||gs.includes(2)||gs.includes(3)) {
        if(motion===null)fail(line,'Axis words after G80 need an explicit motion command.');
        if(!scale)fail(line,'Set G20 or G21 before motion.');
        const start=position.slice(), end=position.slice();
        for(let a=0;a<3;a++)if(axes[a] in words){
          if(!absolute&&!Number.isFinite(start[a]))fail(line,'Incremental motion starts from an unknown position.');
          end[a]=words[axes[a]]*scale+(absolute?0:start[a]);
          if(!Number.isFinite(end[a])||Math.abs(end[a])>1000000)fail(line,'Work coordinate exceeds the ±1,000,000 mm display range.');
        }
        position=end;moved=true;
        if(!known(start)||!known(end)) {
          if(motion===2||motion===3)fail(line,'Arc starts from an unknown position; first establish X, Y and Z.');
          omitted++;
        } else {
          if(motion!==0 && !(feed>0))fail(line,'Cutting motion requires a positive feed.');
          let points=[start,end], arc=null;
          if(motion===2||motion===3) {
            const [u,v,w,iu,iv]=planes[plane], cw=motion===2;
            let cu,cv,angle;
            const turns=words.P??1;
            if(!Number.isInteger(turns)||turns<1||turns>1000)fail(line,'Arc P must be an integer from 1 to 1000.');
            if('R' in words) {
              if(['I','J','K'].some(k=>k in words))fail(line,'Arc mixes R and IJK centers.');
              const radius=Math.abs(words.R*scale), dx=end[u]-start[u],dy=end[v]-start[v],chord=Math.hypot(dx,dy);
              if(chord<1e-9||chord>2*radius+1e-7)fail(line,'Invalid radius-format arc.');
              const h=Math.sqrt(Math.max(0,radius*radius-chord*chord/4));
              const candidates=[1,-1].map(sign=>{
                const x=(start[u]+end[u])/2-sign*dy*h/chord;
                const y=(start[v]+end[v])/2+sign*dx*h/chord;
                const s=sweep(Math.atan2(start[v]-y,start[u]-x),Math.atan2(end[v]-y,end[u]-x),cw,false);
                return {x,y,s};
              });
              const choice=candidates.find(c=>words.R>=0?Math.abs(c.s)<=Math.PI+1e-7:Math.abs(c.s)>=Math.PI-1e-7);
              if(!choice)fail(line,'Cannot resolve radius arc.');
              cu=choice.x;cv=choice.y;angle=choice.s;
            } else {
              if(!(iu in words)&&!(iv in words))fail(line,'Missing in-plane arc center.');
              if(arcAbsolute&&(!(iu in words)||!(iv in words)))fail(line,'Absolute arcs require both in-plane center words.');
              for(const k of ['I','J','K'])if(k in words&&k!==iu&&k!==iv)fail(line,'Arc center word is outside the selected plane.');
              cu=(words[iu]??0)*scale+(arcAbsolute?0:start[u]);
              cv=(words[iv]??0)*scale+(arcAbsolute?0:start[v]);
              angle=sweep(Math.atan2(start[v]-cv,start[u]-cu),Math.atan2(end[v]-cv,end[u]-cu),cw,Math.hypot(end[u]-start[u],end[v]-start[v])<1e-9);
            }
            const r=Math.hypot(start[u]-cu,start[v]-cv),rEnd=Math.hypot(end[u]-cu,end[v]-cv),error=Math.abs(r-rEnd);
            if(!Number.isFinite(r)||r>1000000)fail(line,'Arc radius exceeds the display range.');
            if(r<1e-9||error>.5||(error>.005&&error>.001*r))fail(line,'Arc start/end radii disagree.');
            angle+=(cw?-1:1)*TAU*(turns-1);
            const maxAngle=Math.min(Math.PI/18,2*Math.acos(Math.max(-1,Math.min(1,1-.01/r))));
            const steps=Math.max(2,Math.ceil(Math.abs(angle)/Math.max(maxAngle,.0001)));
            if(steps+pointCount>1000000)fail(line,'Arc exceeds display point limit.');
            const a0=Math.atan2(start[v]-cv,start[u]-cu);points=[];
            for(let k=0;k<=steps;k++){
              const t=k/steps,p=start.slice();p[u]=cu+r*Math.cos(a0+angle*t);p[v]=cv+r*Math.sin(a0+angle*t);p[w]=start[w]+(end[w]-start[w])*t;points.push(p);
            }
            points[0]=start;points[points.length-1]=end;
            arc={plane,radius:r,sweep:angle,center:[cu,cv],helical:Math.abs(end[w]-start[w])>1e-8};
          }
          if(distance(start,end)>1e-10||arc) {
            const zChange=Math.abs(end[2]-start[2])>1e-8;
            const xyChange=Math.hypot(end[0]-start[0],end[1]-start[1])>1e-8;
            add({line,kind:motion===0?'rapid':(arc?.helical||zChange&&xyChange?'ramp':'cut'),points,feed,motion,arc,adjusted});
          }
        }
      }
      if(ms.includes(0)||ms.includes(1))add({line,kind:'pause',optional:ms.includes(1),points:known(position)?[position.slice()]:null});
      if(ms.includes(2)||ms.includes(30)){add({line,kind:'end',points:known(position)?[position.slice()]:null});break;}
    }
    if(commentDepth)throw Error('Unclosed parenthesized comment.');
    const moves=records.filter(r=>r.points&&r.points.length>1);
    if(!moves.length)throw Error('No fully positioned XYZ toolpath found.');
    if(omitted)warnings.push(`${omitted} initial/repositioning blocks omitted because their starting work position is unknown.`);
    if(machineMoves)warnings.push(`${machineMoves} G53 machine-coordinate moves are listed but not plotted: machine/work offsets are unavailable.`);
    if(toolChanges)warnings.push('Tool-change motion is machine-specific and is not plotted. XYZ is re-established afterward.');
    warnings.push('Commanded cutter-center motion only. No stock removal, fixture collisions, tool-table simulation, or controller acceleration/blending.');
    let length=0;for(const r of moves)for(let i=1;i<r.points.length;i++)length+=distance(r.points[i-1],r.points[i]);
    return {lines,records,warnings,bounds,frame:`G${frame}`,summary:{moves:moves.length,arcs:moves.filter(r=>r.arc).length,
      helicalArcs:moves.filter(r=>r.arc?.helical).length,pauses:records.filter(r=>r.kind==='pause').length,
      minZ:bounds.min[2],maxZ:bounds.max[2],length,points:pointCount}};
  }
  const api={parse};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.NGC=api;
})(typeof globalThis!=='undefined'?globalThis:this);
