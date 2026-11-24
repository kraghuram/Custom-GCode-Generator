"""Geometric and G-code checks for optional aluminum lightening."""
import math
from pathlib import Path
import tempfile
import unittest

import cadquery as cq
from cam import build_plan, config, generate, load_model, lightening_shape, contour_size, contour_tool, area, signed_area
from test_cam import validate_program


class LighteningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = Path(cls.folder.name)/'plate.step'
        plate = cq.Workplane('XY').rect(120,160).extrude(3.175)
        plate = plate.faces('>Z').workplane().pushPoints([(-40,-55),(40,55)]).circle(2).cutThruAll()
        plate = plate.faces('>Z').workplane(centerOption='CenterOfBoundBox').circle(7).cutThruAll()
        # Side notch exercises containment and distances on a concave outer wire.
        notch = cq.Workplane('XY').center(57,0).rect(14,30).extrude(3.175)
        cq.exporters.export(plate.cut(notch).val(),str(cls.path))
        cls.settings = config({'material':'aluminum','lightening_enabled':True,'screw_diameter':8})
        cls.plan = build_plan(cls.path,cls.settings)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_default_off_and_wood_never_generates_lightening(self):
        for settings in ({},{'lightening_enabled':True},{'material':'aluminum'}):
            p = build_plan(self.path,settings)
            self.assertFalse(p['lightening']['enabled'])
            self.assertEqual(p['lightening']['count'],0)
            self.assertFalse(any(f.get('generated') for f in p['features']))
        self.assertEqual(generate(build_plan(self.path)),
                         generate(build_plan(self.path,{'lightening_enabled':False})))

    def test_clearances_containment_connectedness_and_mass_estimate(self):
        p = self.plan
        c = self.settings
        parts,_ = load_model(self.path,c)
        _,solid,face = parts[0]
        generated = [f for f in p['inner'] if f.get('generated')]
        self.assertTrue(generated)
        remaining = solid
        cuts = []
        for f in p['features']:
            opening = cq.Solid.makeCylinder(f['target']/2,c['thickness'],
                                           cq.Vector(*f['center'],-c['thickness']))
            if not f.get('generated'):
                remaining = remaining.cut(opening)
                continue
            wire = cq.Wire.makeCircle(f['target']/2,cq.Vector(*f['center'],0),cq.Vector(0,0,1))
            self.assertLess(opening.cut(solid).Volume(),.0001)
            self.assertGreaterEqual(wire.distance(face.outerWire()),c['lightening_border']-1e-6)
            for existing in face.innerWires():
                self.assertGreaterEqual(wire.distance(existing),c['lightening_hole_clearance']-1e-6)
            for original in [f for f in p['features'] if not f.get('generated')]:
                target = cq.Solid.makeCylinder(original['target']/2,c['thickness'],
                                              cq.Vector(*original['center'],-c['thickness']))
                self.assertGreaterEqual(opening.distance(target),c['lightening_hole_clearance']-1e-6)
            for cut in cuts:
                self.assertGreaterEqual(opening.distance(cut),c['lightening_rib']-1e-6)
            self.assertEqual(f['tool'],5)
            self.assertAlmostEqual(2*f['radius']+f['tool'],f['target'])
            cuts.append(opening)
        baseline = remaining.Volume()
        for cut in cuts:
            remaining = remaining.cut(cut)
        self.assertTrue(remaining.isValid())
        self.assertEqual(len(remaining.Solids()),1)
        removed = baseline-remaining.Volume()
        self.assertAlmostEqual(removed,p['lightening']['removed_volume_mm3'],places=4)
        self.assertAlmostEqual(p['lightening']['reduction_percent'],100*removed/solid.Volume())
        self.assertEqual(p['lightening']['count'],len(generated))

    def test_gcode_depth_feeds_and_operation_order(self):
        p = self.plan
        files = generate(p)
        for name,program in files.items():
            validate_program(program,p['stock'],3.175,2 if '_4mm_' in name else 2.5)
        five = next(v for k,v in files.items() if '_5mm_' in k)
        self.assertEqual(five.count('LIGHTENING THROUGH CUT'),p['lightening']['count'])
        self.assertLess(five.rfind('LIGHTENING THROUGH CUT'),five.index('PART 1 OUTER'))
        self.assertIn('F600',five)
        self.assertIn('CONTOUR DEPTH 3.175 MM',five)
        four = next(v for k,v in files.items() if '_4mm_' in k)
        self.assertIn('INSTALL HOLDING SCREWS',four)

    def test_smaller_openings_use_four_mm_contours_not_bores(self):
        p = build_plan(self.path,{'material':'aluminum','lightening_enabled':True,
                                'lightening_diameter':14,'extra_depth_enabled':False})
        added = [f for f in p['inner'] if f.get('generated')]
        self.assertTrue(added)
        self.assertTrue(all(f['tool']==4 and f['kind']=='inner_circle' for f in added))
        four = next(v for k,v in generate(p).items() if '_4mm_' in k)
        self.assertLess(four.index('INSTALL HOLDING SCREWS'),four.index('LIGHTENING THROUGH CUT'))
        self.assertLess(four.rfind('LIGHTENING THROUGH CUT'),four.index('CAD 14 TARGET'))
        self.assertIn('CONTOUR DEPTH 3.175 MM',four)
        self.assertIn('F300',four)

    def test_no_room_is_valid_and_reported(self):
        p = build_plan(self.path,{'material':'aluminum','lightening_enabled':True,'lightening_border':100})
        self.assertTrue(p['lightening']['enabled'])
        self.assertEqual(p['lightening']['count'],0)
        self.assertEqual(p['lightening']['reduction_percent'],0)
        self.assertTrue(any('0 through-cut openings' in n for n in p['notes']))

    def test_multiple_parts_get_independent_patterns(self):
        plate = cq.Workplane('XY').rect(70,100).extrude(3.175).val()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'two.step'
            cq.exporters.export(cq.Compound.makeCompound([plate,plate.translate((90,0,0))]),str(path))
            p = build_plan(path,{'material':'aluminum','lightening_enabled':True})
        self.assertEqual(len(p['lightening']['parts']),2)
        self.assertTrue(all(part['count']>0 for part in p['lightening']['parts']))
        self.assertEqual(len({f['id'] for f in p['features']}),len(p['features']))

    def test_polygon_geometry_clearances_ribs_volume_and_toolpaths(self):
        for pattern,sides in (('rounded_triangle',3),('rounded_hexagon',6)):
            with self.subTest(pattern=pattern):
                settings = dict(self.settings,lightening_pattern=pattern)
                p = build_plan(self.path,settings)
                template = lightening_shape(settings)
                arcs = [e for e in template.Edges() if e.geomType()=='CIRCLE']
                self.assertEqual(len(arcs),sides)
                self.assertTrue(all(abs(e.radius()-3)<1e-7 for e in arcs))
                angle = (sides-2)*math.pi/sides
                expected_area = sides/2*(25/2)**2*math.sin(2*math.pi/sides)
                expected_area -= sides*3**2*(1/math.tan(angle/2)-(math.pi-angle)/2)
                self.assertAlmostEqual(area(template),expected_area,places=5)
                _,solid,face = load_model(self.path,settings)[0][0]
                added = [f for f in p['inner'] if f.get('generated')]
                self.assertTrue(added)
                cuts = []
                triangle_signs = set()
                for f in added:
                    self.assertEqual(f['pattern'],pattern)
                    self.assertEqual(f['kind'],'inner_contour')
                    self.assertEqual(f['tool'],contour_tool(settings,contour_size(template)))
                    self.assertGreater(signed_area(f['points']),0)
                    boundary = cq.Wire.makePolygon([cq.Vector(x,y,0) for x,y in f['boundary']])
                    opening = cq.Solid.extrudeLinear(boundary,[],cq.Vector(0,0,-3.175))
                    self.assertLess(opening.cut(solid).Volume(),.0001)
                    self.assertGreaterEqual(boundary.distance(face.outerWire()),settings['lightening_border']-.03)
                    for existing in face.innerWires():
                        self.assertGreaterEqual(boundary.distance(existing),settings['lightening_hole_clearance']-.03)
                    for existing in [g for g in p['features'] if not g.get('generated')]:
                        target = cq.Solid.makeCylinder(existing['target']/2,3.175,cq.Vector(*existing['center'],-3.175))
                        self.assertGreaterEqual(opening.distance(target),settings['lightening_hole_clearance']-.03)
                    for prior in cuts:
                        self.assertGreaterEqual(opening.distance(prior),settings['lightening_rib']-.03)
                    for a,b in zip(f['points'],f['points'][1:]):
                        for x,y in (a,b,[(a[0]+b[0])/2,(a[1]+b[1])/2]):
                            self.assertGreaterEqual(boundary.distance(cq.Vertex.makeVertex(x,y,0)),f['tool']/2-.03)
                    cuts.append(opening)
                    box=boundary.BoundingBox()
                    triangle_signs.add(1 if cq.Face.makeFromWires(boundary).Center().y>(box.ymin+box.ymax)/2 else -1)
                if sides==3:
                    self.assertEqual(triangle_signs,{-1,1})
                remaining=solid.cut(cq.Compound.makeCompound(cuts))
                self.assertTrue(remaining.isValid())
                self.assertEqual(len(remaining.Solids()),1)
                self.assertAlmostEqual(p['lightening']['removed_volume_mm3'],len(added)*expected_area*3.175,places=4)
                files=generate(p)
                total=0
                for name,program in files.items():
                    validate_program(program,p['stock'],3.175,2 if '_4mm_' in name else 2.5)
                    total += program.count('LIGHTENING THROUGH CUT')
                    if 'LIGHTENING THROUGH CUT' in program:
                        self.assertIn(pattern.upper(),program)
                        self.assertIn('CORNER R3 MM',program)
                        if 'PART 1 OUTER' in program:
                            self.assertLess(program.rfind('LIGHTENING THROUGH CUT'),program.index('PART 1 OUTER'))
                self.assertEqual(total,len(added))

    def test_pattern_validation_and_cutter_radius_limits(self):
        for value in ('triangles','',None,True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                config({'lightening_pattern':value})
        for pattern in ('rounded_triangle','rounded_hexagon'):
            for corner in (0,-1,True,float('nan'),1,20):
                with self.subTest(pattern=pattern,corner=corner), self.assertRaises(ValueError):
                    config({'material':'aluminum','lightening_enabled':True,
                            'lightening_pattern':pattern,'lightening_corner_radius':corner})
        self.assertEqual(config()['lightening_pattern'],'circle')
        # The default triangle's smaller rounded bound is <18 mm; the hexagon is >18.
        for pattern,tool in (('rounded_triangle',4),('rounded_hexagon',5)):
            c=config({'material':'aluminum','lightening_enabled':True,'lightening_pattern':pattern})
            self.assertEqual(contour_tool(c,contour_size(lightening_shape(c))),tool)
        for pattern in ('rounded_triangle','rounded_hexagon'):
            p=build_plan(self.path,{'lightening_enabled':True,'lightening_pattern':pattern})
            self.assertFalse(p['lightening']['enabled'])
            self.assertFalse(any(f.get('generated') for f in p['features']))

    def test_invalid_values_and_candidate_limit(self):
        for key in ('lightening_diameter','lightening_rib','lightening_border','lightening_hole_clearance'):
            for value in (0,-1,True,float('nan')):
                with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                    config({key:value})
        for value in (4,5):
            with self.assertRaisesRegex(ValueError,'exceed 5'):
                config({'material':'aluminum','lightening_enabled':True,'lightening_diameter':value})
        with self.assertRaises(ValueError):
            config({'lightening_enabled':'yes'})
        from cam import lightening_openings
        solid = cq.Workplane('XY').rect(300,300).extrude(-3.175).val()
        face = max(solid.Faces(),key=lambda f:f.Center().z)
        with self.assertRaisesRegex(ValueError,'1000'):
            lightening_openings(1,solid,face,[],config({'material':'aluminum','lightening_enabled':True,
                               'lightening_diameter':6,'lightening_rib':.01}))


if __name__ == '__main__':
    unittest.main()
