"""Integration checks for automatic retained-rib lightening."""
from pathlib import Path
import tempfile
import unittest
import cadquery as cq
from shapely.geometry import LineString,Point,Polygon
from cam import build_plan, config, generate
from test_cam import validate_program


class LighteningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=tempfile.TemporaryDirectory()
        cls.path=Path(cls.folder.name)/'plate.step'
        plate=cq.Workplane('XY').rect(120,160).extrude(3.175)
        plate=plate.faces('>Z').workplane().pushPoints([(-40,-55),(40,55)]).circle(2).cutThruAll()
        plate=plate.faces('>Z').workplane(centerOption='CenterOfBoundBox').circle(7).cutThruAll()
        plate=plate.faces('>Z').workplane().center(0,35).rect(18,8).cutThruAll()
        notch=cq.Workplane('XY').center(57,0).rect(14,30).extrude(3.175)
        cq.exporters.export(plate.cut(notch).val(),str(cls.path))
        cls.settings=dict(material='aluminum',lightening_enabled=True,screw_diameter=8)
        cls.plan=build_plan(cls.path,cls.settings)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_default_off_and_wood_never_generates(self):
        for settings in ({},{'lightening_enabled':True},{'material':'aluminum'}):
            plan=build_plan(self.path,settings)
            self.assertFalse(plan['lightening']['enabled'])
            self.assertFalse(any(f.get('generated') for f in plan['features']))
        self.assertEqual(generate(build_plan(self.path)),
                         generate(build_plan(self.path,{'lightening_enabled':False})))

    def test_legacy_patterns_migrate_to_automatic_ribs(self):
        for pattern in ('circle','rounded_triangle','rounded_hexagon','auto_ribs'):
            c=config({'lightening_pattern':pattern,'lightening_diameter':25})
            self.assertEqual(c['rib_layout_mode'],'auto')
            self.assertNotIn('lightening_pattern',c)
            self.assertNotIn('lightening_diameter',c)
        c=config({'lightening_pattern':'custom_ribs','rib_connections':[['P1-H1','P1-EDGE']]})
        self.assertEqual(c['rib_layout_mode'],'manual')
        with self.assertRaisesRegex(ValueError,'not recognized'):
            config({'lightening_pattern':'grid'})

    def test_auto_network_is_deterministic_connected_and_includes_noncircles(self):
        first=self.plan
        second=build_plan(self.path,self.settings)
        self.assertEqual(first['lightening']['web_edges'],second['lightening']['web_edges'])
        self.assertEqual(first['lightening']['design_hash'],second['lightening']['design_hash'])
        self.assertEqual(len(first['rib_anchors']),4)
        self.assertTrue(any(a['diameter'] is None for a in first['rib_anchors']))
        self.assertTrue(first['lightening']['all_bosses_redundant'])
        self.assertTrue(first['lightening']['web_nodes'])
        self.assertTrue(first['lightening']['web_edges'])
        self.assertTrue(first['lightening']['star_spoke_counts'])
        self.assertTrue(all(item['actual']==item['target']==5
                            for item in first['lightening']['star_spoke_counts']))
        self.assertGreaterEqual(
            sum(edge['source']=='star' for edge in first['lightening']['web_edges']),
            5*len(first['lightening']['star_spoke_counts']))
        self.assertGreater(first['lightening']['count'],0)
        self.assertLessEqual(first['lightening']['max_span_mm'],
                             first['settings']['lightening_max_span']+.01)
        self.assertTrue(all(f['span']<=f['adaptive_span_mm']+.01
                            for f in first['inner'] if f.get('generated')))
        self.assertGreaterEqual(first['lightening']['minimum_angle_deg'],
                                first['settings']['lightening_min_angle']-1e-6)
        self.assertTrue(all(f['minimum_angle']>=first['settings']['lightening_min_angle']-1e-6
                            for f in first['inner'] if f.get('generated')))
        segments=[LineString(edge['points']) for edge in first['lightening']['web_edges']]
        for anchor in (a for a in first['rib_anchors']
                       if a['strong_candidate'] and not a['strong']):
            carrier=[LineString(edge['points']) for edge in first['lightening']['web_edges']
                     if edge['source']=='carrier' and
                     Point(anchor['center']).distance(LineString(edge['points']))<.12]
            self.assertEqual(len(carrier),2)
        for i,a in enumerate(segments):
            endpoints={tuple(a.coords[0]),tuple(a.coords[-1])}
            for b in segments[i+1:]:
                intersection=a.intersection(b)
                if intersection.is_empty:
                    continue
                self.assertLess(intersection.length,1e-7)
                if intersection.geom_type=='Point':
                    self.assertIn(tuple(intersection.coords[0]),
                                  endpoints & {tuple(b.coords[0]),tuple(b.coords[-1])})

    def test_full_protection_and_routes_avoid_unrelated_voids(self):
        plan=self.plan
        self.assertEqual(plan['settings']['lightening_bearing_clearance'],4)
        self.assertEqual(plan['settings']['lightening_hole_clearance'],4)
        anchors={a['id']:a for a in plan['rib_anchors']}
        for feature in (f for f in plan['inner'] if f.get('generated')):
            opening=Polygon(feature['boundary'])
            centerline=LineString(feature['points'])
            for anchor in anchors.values():
                if not (anchor['bearing'] or anchor['strong']):
                    continue
                gap=(plan['settings']['lightening_bearing_clearance'] if anchor['bearing']
                     else plan['settings']['lightening_hole_clearance'])
                self.assertGreaterEqual(opening.distance(Polygon(anchor['boundary'])),gap-1e-5)
                self.assertGreaterEqual(centerline.distance(Polygon(anchor['boundary'])),
                                        gap+feature['tool']/2-.05)
        for edge in plan['lightening']['web_edges']:
            route=LineString(edge['points'])
            for anchor in anchors.values():
                if not (anchor['bearing'] or anchor['strong']):
                    continue
                self.assertLess(route.intersection(Polygon(anchor['boundary'])).length,1e-7)

    def test_selected_four_mm_hole_gets_protected_boss(self):
        ident=next(a['id'] for a in self.plan['rib_anchors'] if a['strong_candidate'])
        plan=build_plan(self.path,dict(self.settings,strong_hole_ids=[ident]))
        selected=next(a for a in plan['rib_anchors'] if a['id']==ident)
        self.assertTrue(selected['strong'])
        boundary=Polygon(selected['boundary'])
        for feature in (f for f in plan['inner'] if f.get('generated')):
            self.assertGreaterEqual(
                Polygon(feature['boundary']).distance(boundary),
                plan['settings']['lightening_hole_clearance']-1e-5)
        self.assertEqual(plan['settings']['strong_hole_ids'],[ident])
        self.assertTrue(all(item['actual']==item['target']==5
                            for item in plan['lightening']['star_spoke_counts']))
        self.assertEqual(len(plan['lightening']['star_spoke_counts']),2)

    def test_star_rotation_changes_layout_but_keeps_exact_spokes(self):
        rotated=build_plan(self.path,dict(self.settings,star_rotation_deg=18))
        self.assertNotEqual(rotated['lightening']['design_hash'],
                            self.plan['lightening']['design_hash'])
        self.assertTrue(all(item['actual']==item['target']==5
                            for item in rotated['lightening']['star_spoke_counts']))

    def test_gcode_mass_and_operation_order(self):
        plan=self.plan
        self.assertGreater(plan['lightening']['removed_volume_mm3'],0)
        self.assertGreater(plan['lightening']['reduction_percent'],0)
        files=generate(plan)
        total=0
        for name,body in files.items():
            validate_program(body,plan['stock'],3.175,2 if '_4mm_' in name else 2.5)
            total+=body.count('AUTOMATIC RIB LIGHTENING THROUGH CUT')
            if 'AUTOMATIC RIB LIGHTENING THROUGH CUT' in body and 'PART 1 OUTER' in body:
                self.assertLess(body.rfind('AUTOMATIC RIB LIGHTENING THROUGH CUT'),
                                body.index('PART 1 OUTER'))
        self.assertEqual(total,plan['lightening']['count'])

    def test_no_room_and_multiple_parts(self):
        empty=build_plan(self.path,dict(self.settings,lightening_border=100))
        self.assertEqual(empty['lightening']['count'],0)
        plate=cq.Workplane('XY').rect(70,100).extrude(3.175).val()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'two.step'
            cq.exporters.export(cq.Compound.makeCompound([plate,plate.translate((90,0,0))]),str(path))
            plan=build_plan(path,{'material':'aluminum','lightening_enabled':True})
        self.assertEqual(len(plan['lightening']['parts']),2)
        self.assertTrue(all(part['count']>0 for part in plan['lightening']['parts']))

    def test_invalid_values(self):
        for key in ('lightening_rib','lightening_border','lightening_hole_clearance'):
            for value in (0,-1,True,float('nan')):
                with self.subTest(key=key,value=value),self.assertRaises(ValueError):
                    config({key:value})
        for value in ('dense','',None,True):
            with self.subTest(value=value),self.assertRaises(ValueError):
                config({'rib_layout_mode':value})
        with self.assertRaises(ValueError):
            config({'lightening_enabled':'yes'})
        for value in (0,10,True,float('nan')):
            with self.assertRaises(ValueError):
                config({'material':'aluminum','lightening_enabled':True,'lightening_max_span':value})
        with self.assertRaises(ValueError):
            config({'material':'aluminum','lightening_enabled':True,
                    'lightening_max_span':55,'lightening_near_hole_span':60})
        with self.assertRaises(ValueError):
            config({'web_edges':[{'part':1,'points':[[0,0],[0,0]]}]})
        with self.assertRaises(ValueError):
            build_plan(self.path,dict(self.settings,strong_hole_ids=['P1-H999']))
        for value in (-1,72,True,float('nan')):
            with self.assertRaises(ValueError):
                config({'star_rotation_deg':value})


if __name__=='__main__':
    unittest.main()
