"""Regression checks for retained-rib geometry, connections and actual toolpaths."""
from pathlib import Path
import tempfile
import unittest
import cadquery as cq
from shapely.geometry import Polygon,LineString
from shapely.ops import unary_union
from cam import build_plan,config,generate,load_model,wire_points
from rib_geometry import validate_connections,buffer
from test_cam import validate_program


class RibTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=tempfile.TemporaryDirectory()
        cls.path=Path(cls.folder.name)/'ribs.step'
        part=cq.Workplane('XY').rect(120,160).extrude(3.175)
        part=part.faces('>Z').workplane().pushPoints([(-35,-55),(35,-55),(-35,55),(35,55)]).circle(2).cutThruAll()
        part=part.faces('>Z').workplane(centerOption='CenterOfBoundBox').circle(7).cutThruAll()
        cq.exporters.export(part.val(),str(cls.path))
        base=build_plan(cls.path,{'material':'aluminum'})
        nodes=base['rib_anchors']
        center=next(a for a in nodes if a['bearing'])
        corners=[a for a in nodes if not a['bearing']]
        corners.sort(key=lambda a:(a['center'][1],a['center'][0]))
        a,b,c,d=[a['id'] for a in corners]
        connections=[[center['id'],x] for x in (a,b,c,d)]
        connections += [[a,b],[a,c],[b,d],[c,d]]
        connections += [[node,'P1-EDGE'] for node in (a,b,c,d)]
        cls.settings=dict(material='aluminum',lightening_enabled=True,rib_layout_mode='manual',
                          lightening_rib=8,lightening_border=8,lightening_hole_clearance=8,
                          lightening_bearing_clearance=12,lightening_max_span=200,
                          lightening_near_hole_span=200,
                          strong_hole_ids=[a,b,c,d],
                          rib_connections=connections)
        cls.plan=build_plan(cls.path,cls.settings)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_connections_produce_machinable_openings_and_keep_protected_material(self):
        p=self.plan
        self.assertGreater(p['lightening']['count'],0)
        self.assertEqual(len(p['lightening']['rib_lines']),len(self.settings['rib_connections']))
        _,solid,face=load_model(self.path,p['settings'])[0][0]
        cuts=[]
        hole_by_id={f['id']:f for f in p['features'] if not f.get('generated')}
        baseline=solid
        targets=[]
        for f in hole_by_id.values():
            target=cq.Solid.makeCylinder(f['target']/2,3.175,cq.Vector(*f['center'],-3.175))
            baseline=baseline.cut(target)
            targets.append((f,target))
        removed=0
        for f in p['inner']:
            if not f.get('generated'):continue
            boundary=cq.Wire.makePolygon([cq.Vector(x,y,0) for x,y in f['boundary']])
            cut=cq.Solid.extrudeLinear(boundary,[],cq.Vector(0,0,-3.175))
            self.assertLess(cut.cut(solid).Volume(),.0001)
            self.assertGreaterEqual(boundary.distance(face.outerWire()),8-1e-5)
            poly=Polygon(f['boundary'])
            self.assertTrue(poly.is_valid)
            self.assertEqual(len(poly.interiors),0)
            for original,target in targets:
                clearance=12 if abs(original['nominal']-14)<.005 else 8
                self.assertGreaterEqual(cut.distance(target),clearance-1e-5)
            for line in p['lightening']['rib_lines']:
                self.assertGreaterEqual(poly.distance(LineString(line['points'])),4-1e-5)
            path=LineString(f['points'])
            sweep=buffer(path,f['tool']/2)
            self.assertLess(sweep.difference(poly).area,.0001)
            self.assertGreater(poly.area,50)
            cuts.append(cut)
            removed+=cut.Volume()
        remaining=baseline.cut(cq.Compound.makeCompound(cuts))
        self.assertTrue(remaining.isValid())
        self.assertEqual(len(remaining.Solids()),1)
        self.assertAlmostEqual(p['lightening']['removed_volume_mm3'],removed,places=4)
        self.assertAlmostEqual(p['lightening']['reduction_percent'],100*removed/solid.Volume(),places=4)
        for name,body in generate(p).items():
            validate_program(body,p['stock'],3.175,2 if '_4mm_' in name else 2.5)
            if 'AUTOMATIC RIB LIGHTENING' in body:
                self.assertIn('CONTOUR DEPTH 3.175 MM',body)
                if 'PART 1 OUTER' in body:
                    self.assertLess(body.rfind('AUTOMATIC RIB LIGHTENING'),body.index('PART 1 OUTER'))

    def test_unconnected_islands_kept_solid(self):
        settings=dict(self.settings,rib_connections=[])
        with self.assertRaisesRegex(ValueError,'two independent manual paths'):
            build_plan(self.path,settings)

    def test_disable_and_wood_preserve_existing_paths(self):
        baseline=generate(build_plan(self.path,{'material':'aluminum'}))
        self.assertEqual(generate(build_plan(self.path,dict(self.settings,lightening_enabled=False))),baseline)
        wood=build_plan(self.path,dict(self.settings,material='wood'))
        self.assertEqual(wood['lightening']['count'],0)
        self.assertEqual(generate(wood),generate(build_plan(self.path)))

    def test_reference_validation_and_connection_normalization(self):
        nodes=self.plan['rib_anchors']
        ident=nodes[0]['id']
        with self.assertRaisesRegex(ValueError,'Unknown rib'):
            build_plan(self.path,dict(self.settings,rib_connections=[[ident,'P1-H999']]))
        with self.assertRaisesRegex(ValueError,'same plate'):
            validate_connections([[ident,'P2-H1']],nodes+[dict(id='P2-H1',part=2)])
        c=config({'rib_connections':[[ident,'P1-EDGE'],['P1-EDGE',ident]]})
        self.assertEqual(len(c['rib_connections']),1)
        for pairs in ('invalid',[[ident,ident]],[[ident,3]],[[ident]],[[ident,'P1-EDGE']]*301):
            with self.subTest(pairs=str(pairs)[:80]),self.assertRaises(ValueError):config({'rib_connections':pairs})
        for value in (0,-1,True,float('nan')):
            for key in ('lightening_bearing_clearance','lightening_min_area'):
                with self.assertRaises(ValueError):config({key:value})
        with self.assertRaises(ValueError):
            config({'strong_hole_ids':['P1-H1',3]})
        with self.assertRaisesRegex(ValueError,'2.55'):
            config(dict(self.settings,lightening_corner_radius=2))

    def test_connections_follow_changed_stock_zero_and_cut_depth(self):
        p=build_plan(self.path,dict(self.settings,stock_extra_x=0,stock_extra_y=0,extra_depth_enabled=False))
        old={a['id']:a for a in self.plan['rib_anchors']}
        for a in p['rib_anchors']:
            for axis in (0,1):self.assertAlmostEqual(a['center'][axis],old[a['id']]['center'][axis]-6.35)
        for line in p['lightening']['rib_lines']:
            self.assertTrue(all(0<=x<=120 and 0<=y<=160 for x,y in line['points']))
        self.assertTrue(any('CONTOUR DEPTH 3.175 MM' in body for body in generate(p).values()))

    def test_minimum_area_skips_small_regions(self):
        p=build_plan(self.path,dict(self.settings,lightening_min_area=1e6))
        self.assertEqual(p['lightening']['count'],0)
        self.assertGreater(p['lightening']['skipped_regions'],0)


if __name__=='__main__':unittest.main()
