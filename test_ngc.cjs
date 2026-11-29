const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {parse}=require('./ngc.js');
const lastMove=p=>p.records.filter(r=>r.points?.length>1).at(-1);
const program=body=>parse('G21 G90 G17 G91.1\nG0 X0 Y0 Z5\nF100\n'+body+'\nM30');
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-6,`${a} != ${b}`);

test('generated 4 mm program has intended arcs, depths, pause and source lines',()=>{
 const p=parse(fs.readFileSync(path.join(__dirname,'output/TopPlate_4mm_REVIEW.ngc'),'utf8'));
 assert.equal(p.summary.arcs,2206);assert.equal(p.summary.helicalArcs,2112);assert.equal(p.summary.pauses,1);near(p.summary.minZ,-3.375);
 const diameters=[...new Set(p.records.filter(r=>r.arc).map(r=>Number((r.arc.radius*2+4).toFixed(3))))].sort((a,b)=>a-b);
 assert.deepEqual(diameters,[4.24,14.3,78.74]);
 for(const r of p.records.filter(r=>r.arc))assert.ok(p.lines[r.line-1].startsWith('G3'));
 assert.equal(p.records.filter(r=>r.kind==='machine').length,3);
});
test('aluminum 5 mm file includes large inner contour and outer moves',()=>{
 const p=parse(fs.readFileSync(path.join(__dirname,'output/aluminum/TopPlate_5mm_REVIEW.ngc'),'utf8'));
 near(p.summary.minZ,-3.375);near(p.bounds.min[0],10.2);near(p.bounds.max[0],255.2);assert.equal(p.summary.arcs,16);assert.equal(p.summary.helicalArcs,8);
 assert.ok(p.records.some(r=>r.kind==='ramp'));assert.equal(p.summary.pauses,0);
});
test('incremental endpoints and inch scaling',()=>{
 const p=parse('G20 G90\nG0 X1 Y2 Z0\nG91 G1 X.5 Y-.25 Z-.125 F10\nM30');
 lastMove(p).points.at(-1).forEach((v,i)=>near(v,[38.1,44.45,-3.175][i]));
 near(lastMove(p).feed,254);
});
test('G17 semicircle with helical Z and exact endpoints',()=>{
 const p=program('G0 X1 Y0 Z0\nG3 X-1 Y0 Z-1 I-1 J0');
 const r=lastMove(p);near(r.arc.sweep,Math.PI);assert.equal(r.arc.helical,true);
 near(r.points[9][1],1);near(r.points[9][2],-.5);assert.deepEqual(r.points.at(-1),[-1,0,-1]);
});
test('G18 is the right-handed ZX plane',()=>{
 const r=lastMove(program('G0 X1 Y0 Z0\nG18 G2 X0 Z1 I-1 K0'));
 near(r.arc.sweep,-Math.PI/2);const i=Math.floor(r.points.length/2),angle=Math.PI/2*i/(r.points.length-1);near(r.points[i][0],Math.cos(angle));near(r.points[i][2],Math.sin(angle));
});
test('G19 is YZ with X as the helix axis',()=>{
 const r=lastMove(program('G0 X0 Y1 Z0\nG19 G3 Y0 Z1 X-2 J-1 K0'));
 near(r.arc.sweep,Math.PI/2);assert.equal(r.arc.helical,true);assert.deepEqual(r.points.at(-1),[-2,0,1]);
});
test('absolute arc centers and multi-turn full circles',()=>{
 const r=lastMove(program('G0 X11 Y10 Z0\nG90.1 G3 Z-2 I10 J10 P2'));
 near(r.arc.sweep,4*Math.PI);near(r.arc.radius,1);assert.deepEqual(r.points.at(-1),[11,10,-2]);
});
test('positive R chooses short arc; negative R chooses long arc',()=>{
 const small=lastMove(program('G0 X1 Y0 Z0\nG3 X0 Y1 R1'));
 const large=lastMove(program('G0 X1 Y0 Z0\nG3 X0 Y1 R-1'));
 near(small.arc.sweep,Math.PI/2);near(large.arc.sweep,3*Math.PI/2);
});
test('G53 is never mixed into work geometry or drawn as a false work retract',()=>{
 const p=program('G1 X1 Y1 Z-1\nG53 G0 Z0\nM0\nG0 Z15\nG0 X2 Y2');
 assert.equal(p.records.filter(r=>r.kind==='machine').length,1);
 assert.equal(p.records.find(r=>r.kind==='pause').points,null);
 assert.ok(p.warnings.some(w=>w.includes('G53')));
 const end=lastMove(p);assert.deepEqual(end.points,[[1,1,15],[2,2,15]]);
});
test('rejects unsupported features and malformed arcs instead of showing partial geometry',()=>{
 for(const body of ['G81 X1 Y1 Z-2 R1','G41 G1 X2','G92 X0','G55 G1 X1\nG54 G1 X2','G1 X#1','O100 CALL','G18 G2 X1 Z0 I0 K0','G3 X100 Y0 R1','G3 X1 Y1 I2 J0','G80\nX2'])
   assert.throws(()=>program('G1 X1 Y0 Z0\n'+body),undefined,body);
});
test('comments are data; parentheses, semicolons and N numbers do not affect geometry',()=>{
 const p=parse('%\n(comment\nG1 X999 (not instructions))\nN10 G21 G90\nN20 G0 X0 Y0 Z0\nN30 G1 X2 F100 ; G1 X999\nM30\nG1 X888\n%');
 near(p.bounds.max[0],2);assert.equal(p.records.at(-1).kind,'end');
});
test('PlateCAM adjusted-opening comments mark only their operation',()=>{
 const p=program('(PART 1 INNER_CONTOUR)\n(ADJUSTED OPENING P1-H1 ENLARGED 0.5 MM PER SIDE)\nG1 X1 F100\n(PART 1 OUTER)\nG1 X2');
 const moves=p.records.filter(r=>r.kind==='cut');
 assert.equal(moves.length,2);assert.equal(moves[0].adjusted,true);assert.equal(moves[1].adjusted,false);
});
test('extreme coordinates and arc radii fail before rendering',()=>{
 assert.throws(()=>program('G1 X1000001'),/display range/);
 assert.throws(()=>program('G3 X0 Y0 I1000001 J0'),/display range/);
 assert.throws(()=>program('G90 G91 G1 X1'),/Conflicting modal/);
 assert.throws(()=>program('G3'),/Missing in-plane arc center/);
});
test('original Fusion file including its G18 lead-in arcs',{skip:!fs.existsSync('/Users/rkothakota/Downloads/CNC/TopPlate_4mm.ngc')},()=>{
 const p=parse(fs.readFileSync('/Users/rkothakota/Downloads/CNC/TopPlate_4mm.ngc','utf8'));
 near(p.summary.minZ,-3.175);assert.equal(p.summary.moves,17538);assert.ok(p.records.some(r=>r.arc?.plane===18));
});
