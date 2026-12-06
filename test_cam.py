"""Geometry and output regression checks; run with python -m unittest -v."""
import json
import math
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import cadquery as cq
import cam
from cam import DEFAULTS, build_plan, config, generate, signed_area, export, cutting_depth
from shapely.geometry import LineString, Polygon

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT/'examples'/'TopPlate.step'


def validate_program(program, stock, depth, tool_radius):
    """Independent modal-motion check, including arc radii and XY rapid height."""
    position = {}
    feed = None
    mode = None
    min_z = 0
    arcs = 0
    arc_diameters = []
    for raw in program.splitlines():
        line = re.sub(r'\([^)]*\)', '', raw)
        words = [(a,float(b)) for a,b in re.findall(r'([A-Z])([-+]?\d*\.?\d+)',line)]
        w = dict(words)
        if not w:
            continue
        for a,b in words:
            if a == 'G' and b in (0,1,2,3):
                mode = int(b)
        if 'G53' in line:
            position.pop('Z', None)
            continue
        previous = position.copy()
        position.update({a:b for a,b in words if a in 'XYZ'})
        if 'F' in w:
            feed = w['F']
        if any(a in w for a in 'XYZ'):
            if mode == 0 and ('X' in w or 'Y' in w):
                assert previous.get('Z', -999) >= 15 - 1e-6, raw
            if 'X' in position and 'Y' in position:
                assert tool_radius <= position['X'] <= stock['x']-tool_radius, raw
                assert tool_radius <= position['Y'] <= stock['y']-tool_radius, raw
            if 'Z' in position:
                min_z = min(min_z, position['Z'])
                assert position['Z'] >= -depth - 1e-5, raw
            if mode in (1,2,3):
                assert feed and feed <= 1524, raw
            if mode in (2,3) and any(a in w for a in 'XYZ'):
                cx = previous['X'] + w.get('I',0)
                cy = previous['Y'] + w.get('J',0)
                r1 = math.hypot(previous['X']-cx, previous['Y']-cy)
                r2 = math.hypot(position['X']-cx, position['Y']-cy)
                assert abs(r1-r2) < 0.00002, raw
                assert r1 > 0.01, raw
                arc_diameters.append(2*(r1+tool_radius))
                arcs += 1
    assert abs(min_z + depth) < 1e-5
    assert program.rstrip().endswith('M30\n%')
    assert 'F22000' not in program
    return dict(arcs=arcs, minimum_z=min_z, rapid_xy_clearance_checked=True,
                swept_circle_diameters=sorted(set(round(d,3) for d in arc_diameters)),
                arc_radii_checked=True, tool_center_bounds_checked=True)


class CAMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = build_plan(SAMPLE)

    def test_topplate_geometry_and_overrides(self):
        p = self.plan
        self.assertEqual((len(p['bores']),len(p['inner']),len(p['outer'])),(44,3,1))
        self.assertAlmostEqual(p['stock']['x'],252.7,places=4)
        self.assertAlmostEqual(p['stock']['y'],303.75,places=4)
        self.assertTrue(p['stock']['rotated'])
        self.assertEqual(sum(abs(f['target']-14.3)<1e-5 for f in p['inner']),2)
        for f in p['bores']:
            self.assertAlmostEqual(f['target'],4.24)
            self.assertAlmostEqual(f['radius'],.12)
        self.assertTrue(any(abs(f['target']-78.74)<1e-5 for f in p['inner']))
        self.assertLess(signed_area(p['outer'][0]['points']),0)
        outer = p['outer'][0]['points']
        self.assertAlmostEqual(min(x for x,y in outer),4.35,places=4)
        self.assertAlmostEqual(max(x for x,y in outer),248.35,places=4)
        self.assertAlmostEqual(min(y for x,y in outer),4.35,places=4)
        self.assertAlmostEqual(max(y for x,y in outer),299.4,places=4)
        perimeter = sum(math.dist(a,b) for a,b in zip(outer,outer[1:]))
        self.assertAlmostEqual(perimeter, 2*(240+291.05)+2*math.pi*2, delta=.2)

    def test_program_motion_and_tool_separation(self):
        plan = build_plan(SAMPLE, {'material':'aluminum'})
        files = generate(plan)
        four = next(v for k,v in files.items() if '_4mm_' in k)
        five = next(v for k,v in files.items() if '_5mm_' in k)
        self.assertIn('T1 M6\nG43 H1',four)
        self.assertIn('T2 M6\nG43 H2',five)
        self.assertEqual(four.count('\nM0\n'),1)
        self.assertNotIn('\nM0\n',five)
        self.assertIn('M5\nG53 G0 Z0\n(INSTALL',four)
        results = {k:validate_program(v,self.plan['stock'],3.175,2 if '_4mm_' in k else 2.5)
                   for k,v in files.items()}
        four_result = next(v for k,v in results.items() if '_4mm_' in k)
        self.assertEqual(four_result['swept_circle_diameters'],[4.24])
        five_result = next(v for k,v in results.items() if '_5mm_' in k)
        self.assertEqual(five_result['swept_circle_diameters'],[14.3,78.74])
        bearing_contours = five.split('(PART 1 OUTER)',1)[0]
        contour_count = bearing_contours.count('(2D CONTOUR - 5MM CUTTER)')
        depth_count = bearing_contours.count('(CONTOUR DEPTH ')
        self.assertEqual(depth_count,2*contour_count)
        self.assertEqual(sum(line.startswith('G3 X')
                             for line in bearing_contours.splitlines()),2*depth_count)
        self.assertFalse(any(line.startswith('G3 X') and ' Z' in line
                             for line in bearing_contours.splitlines()))
        destination = ROOT/'output'/'aluminum'
        destination.mkdir(parents=True,exist_ok=True)
        (destination/'validation.json').write_text(json.dumps(results,indent=2)+'\n')

    def test_aluminum_can_force_all_contours_to_four_mm(self):
        plan = build_plan(
            SAMPLE, {'material':'aluminum','contour_tools':'4'})
        self.assertTrue(all(f['tool'] == 4
                            for f in plan['inner'] + plan['outer']))
        files = generate(plan)
        self.assertEqual(len(files),1)
        self.assertIn('_4mm_',next(iter(files)))
        self.assertTrue(all(f['tool'] == 4 for f in plan['features']))

    def model_plan(self, shape, settings=None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'test.step'
            cq.exporters.export(shape,str(path))
            return build_plan(path,settings)

    def test_polygon_offset_fallback_handles_kernel_failure(self):
        class BrokenWire:
            def offset2D(self, *_args, **_kwargs):
                raise ValueError('simulated OpenCascade offset failure')

        square = [[0,0],[10,0],[10,10],[0,10],[0,0]]
        with patch('cam.area',return_value=100), patch('cam.wire_points',return_value=square):
            points = cam.offset(BrokenWire(),2,True)
        self.assertGreater(abs(signed_area(points)),100)
        self.assertGreater(len(points),len(square))

    def test_arbitrary_inner_contour_and_two_parts(self):
        a = cq.Workplane('XY').rect(35,60).extrude(3.175)
        a = a.faces('>Z').workplane().rect(12,20).cutThruAll().val()
        b = cq.Workplane('XY').center(60,0).rect(35,60).extrude(3.175).val()
        plan = self.model_plan(cq.Compound.makeCompound([a,b]))
        self.assertEqual(len(plan['outer']),2)
        self.assertEqual(len(plan['inner']),1)
        self.assertEqual(plan['inner'][0]['kind'],'inner_contour')
        self.assertGreater(signed_area(plan['inner'][0]['points']),0)
        self.assertEqual(len(generate(plan)),1)

    def test_nominal_clearances_and_size_thresholds(self):
        diameters = [4,5,5.01,14,17.99,18,18.01]
        part = cq.Workplane('XY').rect(120,180).extrude(3.175).val()
        for i,d in enumerate(diameters):
            part = part.cut(cq.Solid.makeCylinder(d/2,5,cq.Vector((i%3-1)*40,(i//3-1)*50,-1)))
        for material in ('wood','polycarbonate','aluminum'):
            p = self.model_plan(part, {'material':material})
            features = {round(f['nominal'],2):f for f in p['features']}
            self.assertAlmostEqual(features[4]['target'],4.24)
            self.assertAlmostEqual(features[14]['target'],14.3)
            self.assertEqual({round(f['nominal'],2) for f in p['bores']},{4,5})
            for d,f in features.items():
                self.assertEqual(f['tool'],5 if material=='aluminum' and d>5.02 else 4)
                self.assertAlmostEqual(2*f['radius']+f['tool'],f['target'])
            self.assertEqual(p['outer'][0]['tool'],5 if material=='aluminum' else 4)

    def test_noncircular_contour_size_uses_smaller_xy_dimension(self):
        part = cq.Workplane('XY').rect(100,150).extrude(3.175)
        part = part.faces('>Z').workplane().center(0,-35).rect(10,50).cutThruAll()
        part = part.faces('>Z').workplane(centerOption='CenterOfBoundBox').center(0,35).rect(20,20).cutThruAll()
        plan = self.model_plan(part.val(), {'material':'aluminum'})
        self.assertEqual(sorted((round(f['size']),f['tool']) for f in plan['inner']),[(10,5),(20,5)])

    def test_extra_depth_and_per_tool_aluminum_passes_in_emitted_motion(self):
        for extra in (False,True):
            plan = build_plan(SAMPLE, {'material':'aluminum',
                                       'extra_depth_enabled':extra,'breakthrough':.25})
            depth = 3.425 if extra else 3.175
            self.assertAlmostEqual(cutting_depth(plan['settings']),depth)
            files = generate(plan)
            for name,program in files.items():
                validate_program(program,plan['stock'],depth,2 if '_4mm_' in name else 2.5)
                labels = [float(v) for v in re.findall(r'\(CONTOUR DEPTH ([\d.]+) MM\)',program)]
                if not labels:
                    self.assertIn('_4mm_',name)
                    continue
                passes = 3 if '_4mm_' in name else 2
                self.assertEqual(sorted(set(round(v,4) for v in labels)),
                                 sorted(set(round(depth*i/passes,4)
                                            for i in range(1,passes+1))))

    def test_wood_uses_only_four_mm_and_export_removes_stale_five_mm(self):
        files = generate(self.plan)
        self.assertEqual(len(files),1)
        self.assertIn('PART 1 OUTER',next(iter(files.values())))
        self.assertTrue(all(f['tool']==4 for f in self.plan['features']+self.plan['outer']))
        with tempfile.TemporaryDirectory() as folder:
            stale = Path(folder)/'TopPlate_5mm_REVIEW.ngc'
            stale.write_text('obsolete program')
            other = Path(folder)/'other-job.ngc'
            other.write_text('keep')
            export(SAMPLE,folder)
            self.assertFalse(stale.exists())
            self.assertEqual(other.read_text(),'keep')

    def test_wood_contours_make_exactly_one_lap_at_final_depth(self):
        for extra in (False, True):
            plan = build_plan(SAMPLE, {'extra_depth_enabled':extra})
            depth = cutting_depth(plan['settings'])
            program = next(iter(generate(plan).values()))
            contours = program.split('\nM0\n',1)[1]
            z, mode, xy_cuts = None, None, 0
            for raw in contours.splitlines():
                line = re.sub(r'\([^)]*\)','',raw)
                words = [(a,float(b)) for a,b in re.findall(r'([A-Z])([-+]?\d*\.?\d+)',line)]
                w = dict(words)
                for a,b in words:
                    if a=='G' and b in (0,1,2,3):
                        mode = b
                if 'Z' in w:
                    z = w['Z']
                if mode in (1,2,3) and any(a in w for a in ('X','Y')):
                    self.assertAlmostEqual(z,-depth,places=5,msg=raw)
                    xy_cuts += 1
            expected = sum(2 if f['kind']=='inner_circle' else len(f['points'])-1
                           for f in plan['inner']+plan['outer'])
            self.assertEqual(xy_cuts,expected)
            self.assertEqual(contours.count('SINGLE FULL-DEPTH CONTOUR'),4)
            self.assertNotIn('CONTOUR DEPTH ',contours)

    def test_quarter_inch_polycarbonate_uses_four_mm_single_pass(self):
        part = cq.Workplane('XY').rect(40,60).extrude(6.35).val()
        plan = self.model_plan(part, {'material':'polycarbonate','thickness':6.35})
        self.assertEqual(plan['settings']['thickness'],6.35)
        self.assertTrue(all(f['tool']==4 for f in plan['features']+plan['outer']))
        files = generate(plan)
        self.assertEqual(len(files),1)
        program = next(iter(files.values()))
        self.assertEqual(program.count('SINGLE FULL-DEPTH CONTOUR'),1)
        self.assertNotIn('CONTOUR DEPTH ',program)
        validate_program(program,plan['stock'],6.35,2)

    def test_spline_edge_plate_generates_sampled_contour(self):
        v = cq.Vector
        wire = cq.Wire.assembleEdges([
            cq.Edge.makeLine(v(-30,-20,0),v(30,-20,0)),
            cq.Edge.makeLine(v(30,-20,0),v(30,10,0)),
            cq.Edge.makeSpline([v(30,10,0),v(20,20,0),v(0,25,0),
                                v(-20,20,0),v(-30,10,0)]),
            cq.Edge.makeLine(v(-30,10,0),v(-30,-20,0)),
        ])
        part = cq.Solid.extrudeLinear(wire,[],v(0,0,6.35))
        plan = self.model_plan(part, {'material':'polycarbonate','thickness':6.35})
        self.assertGreater(len(plan['outlines'][0]['outer']),20)
        self.assertGreater(len(plan['outer'][0]['points']),20)
        program = next(iter(generate(plan).values()))
        self.assertIn('SINGLE FULL-DEPTH CONTOUR 6.35 MM',program)
        validate_program(program,plan['stock'],6.35,2)

    def test_narrow_internal_contour_is_enlarged_and_flagged(self):
        part = cq.Workplane('XY').rect(40,60).extrude(3.175)
        part = (part.faces('>Z').workplane().rect(3,16)
                .cutThruAll().val())
        plan = self.model_plan(part, {'material':'aluminum'})
        adjusted = [f for f in plan['inner'] if f.get('adjusted')]
        self.assertEqual(len(adjusted),1)
        self.assertEqual(adjusted[0]['tool'],4)
        self.assertGreater(adjusted[0]['enlargement_mm'],0)
        self.assertTrue(adjusted[0]['original_boundary'])
        self.assertTrue(adjusted[0]['adjusted_boundary'])
        self.assertTrue(any('orange preview boundaries' in note
                            for note in plan['notes']))
        program = next(iter(generate(plan).values()))
        self.assertIn('(ADJUSTED OPENING P1-H1 ENLARGED ',program)
        validate_program(program,plan['stock'],3.175,2)

    def test_narrow_letter_path_covers_the_complete_shape(self):
        letter = [(0,0),(16,0),(16,3),(3,3),(3,6),(13,6),
                  (13,9),(3,9),(3,12),(16,12),(16,15),(0,15)]
        part = cq.Workplane('XY').rect(40,60).extrude(3.175)
        part = (part.faces('>Z').workplane()
                .polyline([(x-8,y-7.5) for x,y in letter]).close()
                .cutThruAll().val())
        plan = self.model_plan(part, {'material':'aluminum'})
        feature = plan['inner'][0]
        xs = [point[0] for point in feature['points']]
        ys = [point[1] for point in feature['points']]
        self.assertEqual(feature['tool'],4)
        self.assertTrue(feature.get('adjusted'))
        self.assertGreater(max(xs)-min(xs),10)
        self.assertGreater(max(ys)-min(ys),10)
        source = Polygon(feature['source_boundary'])
        swept = LineString(feature['points']).buffer(
            feature['tool']/2, quad_segs=16, join_style='round').buffer(.001)
        missing = source.boundary.difference(swept).length
        self.assertLessEqual(missing, source.length*.05)

    def test_vertical_plate_is_automatically_oriented_to_xy(self):
        vertical = (cq.Workplane('XY').rect(30,60).extrude(3.175).val()
                    .rotate((0,0,0),(1,0,0),90))
        plan = self.model_plan(vertical, {'material':'wood','thickness':3.175})
        self.assertAlmostEqual(plan['stock']['part_x'],30,places=4)
        self.assertAlmostEqual(plan['stock']['part_y'],60,places=4)
        program = next(iter(generate(plan).values()))
        validate_program(program,plan['stock'],3.175,2)

    def test_material_feed_defaults_and_legacy_overrides(self):
        wood = config()
        aluminum = config({'material':'aluminum'})
        polycarbonate = config({'material':'polycarbonate'})
        self.assertEqual((wood['bore_feed4'],wood['contour_feed4'],wood['contour_feed5']),
                         (1524,1524,1000))
        self.assertEqual((aluminum['bore_feed4'],aluminum['contour_feed4'],aluminum['contour_feed5']),
                         (1524,300,600))
        self.assertEqual((aluminum['aluminum_passes4'],aluminum['aluminum_passes5']),
                         (None,None))
        self.assertEqual((polycarbonate['bore_feed4'],polycarbonate['contour_feed4'],
                          polycarbonate['contour_feed5']),(1524,1524,1000))
        legacy = config({'material':'aluminum','feed4':800,'feed5':700,'contour_feed4':350})
        self.assertEqual((legacy['bore_feed4'],legacy['contour_feed4'],legacy['contour_feed5']),
                         (800,350,700))
        self.assertNotIn('feed4',legacy)
        legacy_passes = config({'material':'aluminum','aluminum_passes':4})
        self.assertEqual((legacy_passes['aluminum_passes4'],
                          legacy_passes['aluminum_passes5']), (4,4))
        self.assertNotIn('aluminum_passes',legacy_passes)
        for key in ('bore_feed4','contour_feed4','contour_feed5'):
            for value in (0,-1,True,float('nan'),float('inf')):
                with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                    config({key:value})

    def test_emitted_feeds_are_independent_for_bores_and_both_contour_tools(self):
        for material in ('wood','polycarbonate','aluminum'):
            for overrides in ({}, {'bore_feed4':900,'contour_feed4':275,'contour_feed5':575}):
                plan = build_plan(SAMPLE, {'material':material,**overrides})
                settings = plan['settings']
                for name,program in generate(plan).items():
                    tool = 5 if '_5mm_' in name else 4
                    kind = None
                    seen = set()
                    feeds = []
                    def check_feeds():
                        if feeds:
                            expected = settings['bore_feed4' if kind=='bore' else f'contour_feed{tool}']
                            self.assertTrue(all(0 < f <= expected for f in feeds))
                            self.assertAlmostEqual(feeds[-1],expected)
                    for line in program.splitlines():
                        if line.startswith(('(BORE -','(2D CONTOUR -','(PART ')):
                            check_feeds()
                            kind = 'bore' if line.startswith('(BORE -') else 'contour'
                            seen.add(kind)
                            feeds = []
                        if line.startswith(('G1 X','G3 X')):
                            feeds.append(float(re.search(r'F([\d.]+)',line).group(1)))
                    check_feeds()
                    if material != 'aluminum' or tool == 5:
                        self.assertIn('contour',seen)
                    if tool==4:
                        self.assertIn('bore',seen)

    def test_independent_stock_allowances_shift_geometry_and_gcode(self):
        plan = build_plan(SAMPLE, {'stock_extra_x':12.7, 'stock_extra_y':6.35})
        self.assertAlmostEqual(plan['stock']['x'],252.7)
        self.assertAlmostEqual(plan['stock']['y'],297.4)
        self.assertAlmostEqual(plan['stock']['margin_x'],6.35)
        self.assertAlmostEqual(plan['stock']['margin_y'],3.175)
        original = {f['id']:f for f in self.plan['features']}
        for f in plan['features']:
            self.assertAlmostEqual(f['center'][0],original[f['id']]['center'][0])
            self.assertAlmostEqual(f['center'][1],original[f['id']]['center'][1]-3.175)
        program = next(iter(generate(plan).values()))
        first_xy = next(line for line in program.splitlines() if line.startswith('G0 X'))
        x,y = [float(v) for v in re.search(r'X([-\d.]+) Y([-\d.]+)',first_xy).groups()]
        first = plan['bores'][0]
        self.assertAlmostEqual(x,original[first['id']]['center'][0]+first['radius'],places=5)
        self.assertAlmostEqual(y,original[first['id']]['center'][1]-3.175,places=5)

    def test_stock_orientation_can_put_long_side_on_x(self):
        plan = build_plan(SAMPLE, {'stock_orientation':'long_x'})
        self.assertAlmostEqual(plan['stock']['part_x'],291.05,places=4)
        self.assertAlmostEqual(plan['stock']['part_y'],240,places=4)
        self.assertAlmostEqual(plan['stock']['x'],303.75,places=4)
        self.assertAlmostEqual(plan['stock']['y'],252.7,places=4)

    def test_zero_stock_allowances_allow_outer_travel_beyond_stock_edges(self):
        plan = build_plan(SAMPLE, {'stock_extra_x':0,'stock_extra_y':0})
        self.assertAlmostEqual(plan['stock']['x'],240)
        self.assertAlmostEqual(plan['stock']['y'],291.05)
        self.assertAlmostEqual(min(x for x,y in plan['outlines'][0]['outer']),0)
        self.assertAlmostEqual(min(y for x,y in plan['outlines'][0]['outer']),0)
        self.assertAlmostEqual(min(x for x,y in plan['outer'][0]['points']),-2)
        self.assertAlmostEqual(min(y for x,y in plan['outer'][0]['points']),-2)
        program = next(iter(generate(plan).values()))
        self.assertRegex(program,r'G1 X-2(?: |\n)')
        self.assertTrue(any('outside the stock edges' in n for n in plan['notes']))

    def test_stock_allowance_validation_and_legacy_recipes(self):
        c = config({'margin':3,'stock_extra_x':8})
        self.assertEqual((c['stock_extra_x'],c['stock_extra_y']),(8,6))
        self.assertEqual(config({'margin':0})['stock_extra_y'],0)
        self.assertNotIn('margin',c)
        for values in ({'stock_extra_x':-1},{'stock_extra_y':float('nan')},
                       {'stock_extra_x':True},{'margin':-1},{'margin':float('inf')}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                config(values)

    def test_detected_thickness_and_automatic_aluminum_passes(self):
        part = cq.Workplane('XY').rect(30,60).extrude(1.5).val()
        plan = self.model_plan(part, {'material':'aluminum'})
        self.assertAlmostEqual(plan['settings']['thickness'],1.5)
        self.assertEqual((plan['settings']['aluminum_passes4'],
                          plan['settings']['aluminum_passes5']), (2,1))
        program = next(v for k,v in generate(plan).items() if '_5mm_' in k)
        self.assertEqual(program.count('(CONTOUR DEPTH '),1)
        validate_program(program,plan['stock'],1.5,2.5)
        overridden = self.model_plan(
            part, {'material':'aluminum','aluminum_passes5':2})
        self.assertEqual(overridden['settings']['aluminum_passes5'],2)
        program = next(v for k,v in generate(overridden).items()
                       if '_5mm_' in k)
        self.assertEqual(program.count('(CONTOUR DEPTH '),2)

    def test_non_prismatic_mixed_and_requested_thickness_rejected(self):
        with self.assertRaisesRegex(ValueError,'requested 5 mm'):
            self.model_plan(cq.Workplane('XY').rect(30,60).extrude(6).val(),
                            {'thickness':5})
        a = cq.Workplane('XY').rect(20,40).extrude(1.5).val()
        b = cq.Workplane('XY').center(50,0).rect(20,40).extrude(2).val()
        with self.assertRaisesRegex(ValueError,'share one.*thickness'):
            self.model_plan(cq.Compound.makeCompound([a,b]))
        pocket = cq.Workplane('XY').rect(30,60).extrude(3.175)
        pocket = pocket.faces('>Z').workplane().circle(5).cutBlind(-1).val()
        with self.assertRaisesRegex(ValueError,'constant-section'):
            self.model_plan(pocket)

    def test_unmachinable_hole_rejected(self):
        part = cq.Workplane('XY').rect(30,60).extrude(3.175)
        part = part.faces('>Z').workplane().circle(1.5).cutThruAll().val()
        with self.assertRaisesRegex(ValueError,'4.02'):
            self.model_plan(part)

    def test_close_parts_rejected(self):
        a = cq.Workplane('XY').rect(20,40).extrude(3.175).val()
        b = a.translate((23,0,0))
        with self.assertRaisesRegex(ValueError,'separation'):
            self.model_plan(cq.Compound.makeCompound([a,b]))

    def test_diameter_overrides_cannot_merge_openings_or_cross_edges(self):
        part = cq.Workplane('XY').rect(30,60).extrude(3.175)
        paired = part.faces('>Z').workplane().pushPoints([(-2.075,0),(2.075,0)]).circle(2.05).cutThruAll().val()
        with self.assertRaisesRegex(ValueError,'touch or overlap'):
            self.model_plan(paired)
        near_edge = part.faces('>Z').workplane().center(12.9,0).circle(2.05).cutThruAll().val()
        with self.assertRaisesRegex(ValueError,'outer boundary'):
            self.model_plan(near_edge)

    def test_invalid_settings_rejected(self):
        for values in ({'feed4':0},{'feed4':float('nan')},{'breakthrough':-1},
                       {'clearance':.5},{'tool5':1},{'rpm4':22.5}, {'material':'steel'},
                       {'contour_tools':'5'}, {'material':'wood','contour_tools':'4_and_5'},
                       {'stock_orientation':'diagonal'},
                       {'extra_depth_enabled':'false'}, {'aluminum_passes':3.5},
                       {'aluminum_passes':51}, {'aluminum_passes4':3.5},
                       {'aluminum_passes5':51}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                config(values)


if __name__ == '__main__':
    unittest.main()
