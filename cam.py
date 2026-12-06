"""Small, deterministic CAM for flat, constant-thickness STEP plates. Millimeters."""
from __future__ import annotations

import json
import math
import hashlib
from pathlib import Path
import cadquery as cq
from shapely.geometry import Polygon


DEFAULTS = dict(
    material='wood', contour_tools='auto', stock_orientation='long_y',
    extra_depth_enabled=False,
    aluminum_passes4=None, aluminum_passes5=None,
    thickness=None, stock_extra_x=12.7, stock_extra_y=12.7,
    breakthrough=0.20, clearance=15.0,
    approach=1.0, bore_feed4=1524.0, contour_feed4=1524.0, contour_feed5=1000.0, plunge=300.0,
    rpm4=22000, rpm5=22000, tool4=1, tool5=2,
    screw_diameter=4.24, bearing_diameter=14.3, bore_pitch=0.143,
    pause_after_bores=True, machine_retract=0.0,
    lightening_enabled=False, lightening_rib=6.0,
    lightening_border=6.0, lightening_hole_clearance=4.0,
    lightening_corner_radius=2.55, rib_layout_mode='auto',
    rib_layout_version=4, rib_connections=[], web_edges=[], strong_hole_ids=[],
    lightening_bearing_clearance=4.0, lightening_min_area=30.0,
    lightening_max_span=80.0, lightening_near_hole_span=60.0, lightening_min_angle=10.0,
    lightening_target_reduction=60.0, bearing_spoke_count=5, star_rotation_deg=30.0,
)


def config(values=None):
    values = dict(values or {})
    # Migrate recipes created before pass counts were split by cutter.
    legacy_aluminum_passes = values.pop('aluminum_passes', None)
    if legacy_aluminum_passes is not None:
        values.setdefault('aluminum_passes4', legacy_aluminum_passes)
        values.setdefault('aluminum_passes5', legacy_aluminum_passes)
    # Shape-pocket recipes now migrate to automatic ribs. Existing custom-rib
    # recipes with saved connections remain exact/manual layouts.
    legacy_pattern = values.pop('lightening_pattern', None)
    values.pop('lightening_diameter', None)
    if legacy_pattern not in (None, 'circle', 'rounded_triangle', 'rounded_hexagon', 'custom_ribs', 'auto_ribs'):
        raise ValueError('Legacy lightening pattern is not recognized')
    if 'rib_layout_mode' not in values and legacy_pattern is not None:
        values['rib_layout_mode'] = ('manual' if legacy_pattern == 'custom_ribs'
                                     and values.get('rib_connections') else 'auto')
    values.setdefault('rib_connections', [])
    values.setdefault('web_edges', [])
    # Older JSON recipes used a single per-side margin, in millimeters.
    if 'margin' in values:
        margin = values.pop('margin')
        if isinstance(margin, bool) or not isinstance(margin, (int, float)) or not math.isfinite(margin) or margin < 0:
            raise ValueError('Legacy margin must be a finite, nonnegative number')
        values.setdefault('stock_extra_x', 2*margin)
        values.setdefault('stock_extra_y', 2*margin)
    # Preserve saved recipes that applied one feed to every cut with a cutter.
    for legacy, targets in {'feed4':('bore_feed4','contour_feed4'),
                            'feed5':('contour_feed5',)}.items():
        if legacy in values:
            feed = values.pop(legacy)
            for target in targets:
                values.setdefault(target, feed)
    unknown = set(values) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown settings: {', '.join(sorted(unknown))}")
    material_defaults = dict(contour_feed4=300.0, contour_feed5=600.0) if values.get('material') == 'aluminum' else {}
    c = DEFAULTS | material_defaults | values
    for k, v in c.items():
        if k == 'rib_layout_mode':
            if v not in ('auto', 'manual'):
                raise ValueError('Rib layout mode must be auto or manual')
            continue
        if k == 'rib_connections':
            if not isinstance(v,list) or len(v)>300:
                raise ValueError('Rib connections must be a list of at most 300 hole pairs')
            pairs = []
            for pair in v:
                if (not isinstance(pair,list) or len(pair)!=2 or
                    any(not isinstance(s,str) or len(s)>80 for s in pair) or pair[0]==pair[1]):
                    raise ValueError('Each rib connection must contain two distinct hole/border IDs')
                key = sorted(pair)
                if key not in pairs:
                    pairs.append(key)
            c[k] = pairs
            continue
        if k == 'web_edges':
            if not isinstance(v,list) or len(v)>2000:
                raise ValueError('Web edges must be a list of at most 2000 segments')
            edges=[]
            for i,edge in enumerate(v,1):
                if not isinstance(edge,dict) or set(edge)-{'id','part','points','source'}:
                    raise ValueError('Each web edge must contain only id, part, points and source')
                points=edge.get('points')
                part=edge.get('part')
                if (isinstance(part,bool) or not isinstance(part,int) or part<1 or
                    not isinstance(points,list) or len(points)!=2 or
                    any(not isinstance(p,list) or len(p)!=2 or
                        any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in p)
                        for p in points) or math.dist(*points)<.001):
                    raise ValueError(f'Invalid web edge at position {i}')
                edges.append(dict(id=str(edge.get('id',f'E{i}'))[:80],part=part,
                                  points=[[float(x),float(y)] for x,y in points],
                                  source=str(edge.get('source','manual'))[:20]))
            c[k]=edges
            continue
        if k == 'strong_hole_ids':
            if (not isinstance(v,list) or len(v)>300 or
                any(not isinstance(ident,str) or len(ident)>80 for ident in v)):
                raise ValueError('Strong hole IDs must be a list of at most 300 hole IDs')
            c[k]=sorted(set(v))
            continue
        if k == 'material':
            if v not in ('wood', 'aluminum', 'polycarbonate'):
                raise ValueError('Material must be wood, aluminum, or polycarbonate')
            continue
        if k == 'contour_tools':
            if v not in ('auto', '4', '4_and_5'):
                raise ValueError('Contour tools must be auto, 4, or 4_and_5')
            if v == '4_and_5' and c['material'] != 'aluminum':
                raise ValueError('The 5 mm contour cutter is available only for aluminum')
            continue
        if k == 'stock_orientation':
            if v not in ('long_y', 'long_x'):
                raise ValueError('Stock orientation must be long_y or long_x')
            continue
        if k in ('pause_after_bores', 'extra_depth_enabled', 'lightening_enabled'):
            if not isinstance(v, bool):
                raise ValueError(f'{k} must be true or false')
            continue
        if k in ('thickness', 'aluminum_passes4', 'aluminum_passes5') and v is None:
            continue
        label = {'stock_extra_x':'Extra stock X', 'stock_extra_y':'Extra stock Y'}.get(k,k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f'{label} must be a finite number')
        if k in ('stock_extra_x', 'stock_extra_y') and v < 0:
            raise ValueError(f'{label} must be zero or positive')
        if k not in ('machine_retract', 'breakthrough', 'stock_extra_x', 'stock_extra_y',
                     'star_rotation_deg') and v <= 0:
            raise ValueError(f'{k} must be positive')
    if c['thickness'] is not None and not 0.1 <= c['thickness'] <= 50:
        raise ValueError('Stock thickness must be between 0.1 and 50 mm')
    if not 0 <= c['breakthrough'] <= 1:
        raise ValueError('Breakthrough must be between 0 and 1 mm')
    if c['clearance'] <= c['approach']:
        raise ValueError('Clearance must be above approach height')
    for k in ('rpm4', 'rpm5', 'tool4', 'tool5', 'aluminum_passes4',
              'aluminum_passes5', 'rib_layout_version'):
        if c[k] is not None and int(c[k]) != c[k]:
            raise ValueError(f'{k} must be an integer')
    if c['tool4'] == c['tool5']:
        raise ValueError('Use distinct tool numbers for the two cutters')
    if any(c[k] is not None and c[k] > 50
           for k in ('aluminum_passes4', 'aluminum_passes5')):
        raise ValueError('Use at most 50 aluminum contour passes per cutter')
    if not 1 <= c['lightening_target_reduction'] <= 90:
        raise ValueError('Lightening target reduction must be between 1 and 90 percent')
    if not 2 <= c['bearing_spoke_count'] <= 8 or int(c['bearing_spoke_count']) != c['bearing_spoke_count']:
        raise ValueError('Protected-hole spoke count must be an integer from 2 through 8')
    if not 0 <= c['star_rotation_deg'] < 72:
        raise ValueError('Star rotation must be at least 0 and less than 72 degrees')
    if c['lightening_enabled'] and c['material'] == 'aluminum':
        if c['lightening_corner_radius'] < 2.55:
            raise ValueError('Rib mode corner radius must be at least 2.55 mm to support both cutters')
        if c['lightening_max_span'] <= c['lightening_rib']+5:
            raise ValueError('Maximum opening span must exceed rib width by more than 5 mm')
        if not c['lightening_rib']+5 < c['lightening_near_hole_span'] <= c['lightening_max_span']:
            raise ValueError('Near-hole span must exceed rib width by 5 mm and not exceed maximum span')
        if not 5 <= c['lightening_min_angle'] <= 60:
            raise ValueError('Minimum mesh angle must be between 5 and 60 degrees')
    return c


def cutting_depth(c):
    return c['thickness'] + (c['breakthrough'] if c['extra_depth_enabled'] else 0)


def contour_tool(c, size):
    # Aluminum uses the largest cutter that fits. True bores at or below 5 mm
    # are assigned to the 4 mm cutter before contour selection; contours also
    # need 0.02 mm diametral clearance for a valid cutter-center path.
    use_five = (c['material'] == 'aluminum' and
                c['contour_tools'] != '4')
    return 5 if use_five and size > 5.02 + 1e-6 else 4


def contour_size(wire):
    circle = circle_info(wire)
    if circle:
        return circle[1]
    bounds = wire.BoundingBox()
    return min(bounds.xlen, bounds.ylen)


def wire_points(wire, tolerance=0.015):
    """Ordered polyline with chord error <= tolerance; circles use analytic paths."""
    pts, _ = wire.sample(tolerance)
    result = [[p.x, p.y] for p in pts]
    if len(result) < 3:
        # Polygonal wires may return only their endpoints at coarse sampling.
        result = [[v.x, v.y] for v in wire.Vertices()]
    if math.dist(result[0], result[-1]) > 1e-7:
        result.append(result[0])
    return result


def area(wire):
    return cq.Face.makeFromWires(wire).Area()


def signed_area(points):
    return sum(a[0]*b[1] - b[0]*a[1] for a, b in zip(points, points[1:])) / 2


def offset(wire, radius, outside):
    """Return offset points, independent of STEP wire orientation."""
    original = area(wire)
    candidates = []
    for sign in (1, -1):
        try:
            wires = wire.offset2D(sign * radius, kind='arc')
            if len(wires) != 1 or not wires[0].IsClosed() or not wires[0].isValid():
                continue
            a = area(wires[0])
            if (outside and a > original + 1e-6) or (not outside and a < original - 1e-6):
                if abs(wires[0].distance(wire) - radius) > 0.025:
                    continue
                candidates.append(wires[0])
        except Exception:
            continue
    if len(candidates) == 1:
        return wire_points(candidates[0])

    # OpenCascade occasionally fails to offset valid mixed line/arc profiles.
    # Fall back to a sampled planar buffer, while retaining the same single,
    # closed, cutter-clear contour requirements.
    source = Polygon(wire_points(wire))
    if not source.is_valid or source.is_empty:
        raise ValueError('Contour cannot be offset reliably for this cutter; narrow or split feature')
    buffered = source.buffer(radius if outside else -radius,
                             quad_segs=16, join_style='round')
    if (buffered.geom_type != 'Polygon' or buffered.is_empty or
            not buffered.is_valid or len(buffered.interiors) != 0 or
            abs(buffered.boundary.distance(source.boundary) - radius) > 0.025):
        raise ValueError('Contour cannot be offset reliably for this cutter; narrow or split feature')
    return [[float(x), float(y)] for x, y in buffered.exterior.coords]


def cutter_path_covers_boundary(source, path, radius):
    """True when the cutter reaches the complete requested contour boundary."""
    path_polygon = Polygon(path)
    path_bounds = path_polygon.bounds
    source_bounds = source.bounds
    path_width = path_bounds[2] - path_bounds[0]
    path_height = path_bounds[3] - path_bounds[1]
    source_width = source_bounds[2] - source_bounds[0]
    source_height = source_bounds[3] - source_bounds[1]
    # A valid contour may collapse across one narrow dimension to make a slot.
    # Reject it only when both dimensions collapse, which means the offset kept
    # a tiny fragment and lost the rest of a branched shape such as a letter E.
    collapsed = (path_width < source_width * 0.25 and
                 path_height < source_height * 0.25)
    swept = path_polygon.exterior.buffer(
        radius, quad_segs=16, join_style='round')
    compactness = 4 * math.pi * source.area / (source.length ** 2)
    convexity = source.area / source.convex_hull.area
    missing_boundary = source.boundary.difference(swept.buffer(0.001)).length
    # Rounded cutters intentionally leave sharp corners on compact openings.
    # For branched, concave glyphs, require the cutter to follow nearly the
    # complete source boundary so no letter arm can disappear. Long convex
    # slots remain valid even though their compactness is low.
    incomplete_branch = (compactness < 0.55 and
                         convexity < 0.9 and
                         missing_boundary > source.length * 0.05)
    return not collapsed and not incomplete_branch


def adjustable_inner_contour(wire, radius):
    """Return cutter path, adjusted boundary, and outward enlargement."""
    source = Polygon(wire_points(wire))
    try:
        path = offset(wire, radius, False)
        if cutter_path_covers_boundary(source, path, radius):
            return path, None, 0.0
    except ValueError:
        pass
    if not source.is_valid or source.is_empty:
        raise ValueError('Contour cannot be offset reliably for this cutter; narrow or split feature')
    for step in range(1, int(math.ceil(radius / 0.05)) + 1):
        enlargement = step * 0.05
        expanded = source.buffer(enlargement, quad_segs=16, join_style='round')
        center = expanded.buffer(-radius, quad_segs=16, join_style='round')
        if (center.geom_type != 'Polygon' or center.is_empty or
                not center.is_valid or len(center.interiors) != 0 or
                center.area <= 0.0001):
            continue
        swept = center.exterior.buffer(radius, quad_segs=16,
                                       join_style='round')
        path = [[float(x), float(y)] for x, y in center.exterior.coords]
        if not cutter_path_covers_boundary(source, path, radius):
            continue
        machined = source.union(swept)
        if (machined.geom_type != 'Polygon' or machined.is_empty or
                not machined.is_valid or len(machined.interiors) != 0):
            continue
        boundary = [[float(x), float(y)]
                    for x, y in machined.exterior.coords]
        return path, boundary, enlargement
    raise ValueError(
        'Contour remains too narrow or split after safe automatic enlargement')


def circle_info(wire):
    edges = wire.Edges()
    if not edges or any(e.geomType() != 'CIRCLE' for e in edges):
        return None
    radii = [e.radius() for e in edges]
    if max(radii) - min(radii) > 1e-5:
        return None
    if abs(wire.Length() - 2 * math.pi * radii[0]) > 1e-4:
        return None
    centers = [e.arcCenter() for e in edges]
    if any((p - centers[0]).Length > 1e-5 for p in centers):
        return None
    return centers[0], radii[0] * 2


def detect_plate_thickness(solids, requested=None):
    """Return the shared axis and thickness of axis-aligned plate solids."""
    spans = []
    for solid in solids:
        bounds = solid.BoundingBox()
        spans.append((bounds.xlen, bounds.ylen, bounds.zlen))
    candidates = []
    for axis in range(3):
        values = [dimensions[axis] for dimensions in spans]
        thickness = sum(values) / len(values)
        shared = max(values) - min(values) <= 0.005
        thinnest = all(value <= min(dimensions[i] for i in range(3)
                                    if i != axis) + 0.005
                       for value, dimensions in zip(values, spans))
        if shared and thinnest:
            candidates.append((thickness, axis))
    if requested is not None:
        candidates = [item for item in candidates
                      if abs(item[0] - requested) <= 0.005]
    if not candidates:
        detail = ', '.join(
            f'{x:.3f} × {y:.3f} × {z:.3f} mm' for x, y, z in spans)
        if requested is not None:
            raise ValueError(
                f'All parts must share the requested {requested:g} mm '
                f'thickness axis; part bounds: {detail}')
        raise ValueError(
            'STEP parts must share one axis-aligned plate thickness; '
            f'part bounds: {detail}')
    thickness, axis = min(candidates)
    return axis, thickness


def apply_detected_thickness(c, thickness):
    c['thickness'] = round(thickness, 6)
    if c['aluminum_passes4'] is None:
        c['aluminum_passes4'] = max(1, math.ceil(thickness / 1.1))
    if c['aluminum_passes5'] is None:
        c['aluminum_passes5'] = max(1, math.ceil(thickness / 1.6))


def load_model(path, c):
    model = cq.importers.importStep(str(path)).val()
    solids = model.Solids()
    if not solids or any(not s.isValid() for s in solids):
        raise ValueError('STEP must contain valid solid plate parts')
    thickness_axis, thickness = detect_plate_thickness(solids, c['thickness'])
    apply_detected_thickness(c, thickness)
    if thickness_axis == 0:
        model = model.rotate((0, 0, 0), (0, 1, 0), 90)
    elif thickness_axis == 1:
        model = model.rotate((0, 0, 0), (1, 0, 0), 90)
    b = model.BoundingBox()
    rotated = ((c['stock_orientation'] == 'long_y' and b.xlen > b.ylen + 1e-6) or
               (c['stock_orientation'] == 'long_x' and b.ylen > b.xlen + 1e-6))
    if rotated:
        model = model.rotate((0, 0, 0), (0, 0, 1), 90)
    b = model.BoundingBox()
    margin_x, margin_y = c['stock_extra_x']/2, c['stock_extra_y']/2
    model = model.translate((margin_x - b.xmin, margin_y - b.ymin, -b.zmax))
    b = model.BoundingBox()
    parts = []
    for n, solid in enumerate(model.Solids(), 1):
        sb = solid.BoundingBox()
        if abs(sb.zlen - c['thickness']) > 0.005 or abs(sb.zmax) > 0.005:
            raise ValueError(
                f'All parts must be flat in XY, share a top plane, and match the selected '
                f'{c["thickness"]:g} mm stock thickness')
        faces = []
        for face in solid.Faces():
            if face.geomType() == 'PLANE':
                fb = face.BoundingBox()
                if abs(fb.zmin) < 0.005 and abs(fb.zmax) < 0.005:
                    faces.append(face)
        if len(faces) != 1:
            raise ValueError('Each plate needs one continuous, flat top face')
        top = faces[0]
        unsupported = {e.geomType() for w in top.Wires() for e in w.Edges()
                       if e.geomType() not in ('LINE', 'CIRCLE', 'BSPLINE')}
        if unsupported:
            raise ValueError(
                f'Unsupported edge geometry: {", ".join(sorted(unsupported))}; '
                f'use straight, circular, or B-spline edges')
        # Reject pockets, countersinks, side holes, chamfers, and hidden undercuts.
        extrusion = cq.Solid.extrudeLinear(top.outerWire(), top.innerWires(), cq.Vector(0, 0, -c['thickness']))
        missing = extrusion.cut(solid).Volume()
        extra = solid.cut(extrusion).Volume()
        if missing + extra > max(0.001, solid.Volume() * 1e-7):
            raise ValueError('Only constant-section plates with through cuts are supported')
        parts.append((n, solid, top))
    for i, (_, a, face_a) in enumerate(parts):
        for _, other, face_b in parts[i+1:]:
            cutter = max(contour_tool(c, contour_size(face_a.outerWire())),
                         contour_tool(c, contour_size(face_b.outerWire())))
            if a.distance(other) < cutter + .01:
                raise ValueError(f'Parts need more than {cutter} mm separation for independent outer cuts')
    return parts, dict(x=b.xlen + c['stock_extra_x'], y=b.ylen + c['stock_extra_y'],
                       extra_x=c['stock_extra_x'], extra_y=c['stock_extra_y'],
                       margin_x=margin_x, margin_y=margin_y,
                       thickness=c['thickness'], rotated=rotated,
                       part_x=b.xlen, part_y=b.ylen)


def build_plan(path, settings=None):
    c = config(settings)
    parts, stock = load_model(path, c)
    from rib_geometry import anchors_for_parts, rib_openings, validate_connections
    rib_anchors = anchors_for_parts(parts)
    known_strong={a['id'] for a in rib_anchors if a.get('strong_candidate')}
    unknown_strong=set(c['strong_hole_ids'])-known_strong
    if unknown_strong:
        raise ValueError(f'Unknown or non-4 mm structural hole: {sorted(unknown_strong)[0]}')
    for anchor in rib_anchors:
        anchor['strong']=anchor['id'] in c['strong_hole_ids']
    if c['lightening_enabled'] and c['material']=='aluminum':
        if c['rib_layout_mode']=='manual':
            validate_connections(c['rib_connections'],rib_anchors)
    features = []
    outlines = []
    outer_paths = []
    bores = []
    inner_paths = []
    lightening = dict(enabled=c['lightening_enabled'] and c['material']=='aluminum',
                      count=0, removed_volume_mm3=0.0, original_volume_mm3=0.0, parts=[],
                      skipped_regions=0, rib_lines=[], web_edges=[], web_nodes=[],
                      max_span_mm=0.0, minimum_angle_deg=None,
                      all_bosses_redundant=True,initial_edge_count=0,final_edge_count=0,
                      pruned_edge_count=0,eligible_edge_count=0,minimum_boss_edge_connectivity=2,
                      triangle_cells=0,quad_cells=0,irregular_cells=0,
                      machinable_area_mm2=0.0,pruning_local_optimal=True,
                      target_reduction_percent=c['lightening_target_reduction'],
                      bearing_spoke_target=c['bearing_spoke_count'],
                      minimum_bearing_spokes=c['bearing_spoke_count'],
                      bearing_spoke_shortfalls=[],
                      minimum_star_spokes=c['bearing_spoke_count'],
                      star_spoke_shortfalls=[],star_spoke_counts=[],
                      star_spoke_deviations=[],ordinary_holes=0,
                      ordinary_carrier_edges=0,skip_reasons={})
    for n, solid, face in parts:
        opening_solids = []
        blank = cq.Solid.extrudeLinear(face.outerWire(), [], cq.Vector(0,0,-c['thickness']))
        outlines.append(dict(part=n, outer=wire_points(face.outerWire()),
                             inner=[wire_points(w) for w in face.innerWires()]))
        size = contour_size(face.outerWire())
        tool = contour_tool(c, size)
        op = offset(face.outerWire(), tool/2, True)
        if signed_area(op) > 0:  # Outside climb milling: clockwise.
            op = list(reversed(op))
        outer_paths.append(dict(part=n, points=op, kind='outer', tool=tool, size=size))
        for j, wire in enumerate(face.innerWires(), 1):
            ident = f'P{n}-H{j}'
            circle = circle_info(wire)
            if circle:
                center, nominal = circle
                target = nominal
                if any(abs(nominal - d) < 0.005 for d in (4, 4.1)):
                    target = c['screw_diameter']
                elif any(abs(nominal - d) < 0.005 for d in (14, 14.3)):
                    target = c['bearing_diameter']
                is_bore = nominal <= 5 + 1e-6
                tool = 4 if is_bore else contour_tool(c, nominal)
                if target <= tool + .02:
                    raise ValueError(f'{ident}: hole must exceed {tool + .02:.2f} mm for the {tool} mm cutter')
                # Enlarged circular targets must not break into another feature.
                target_wire = cq.Wire.makeCircle(target/2, center, cq.Vector(0, 0, 1))
                removed = cq.Solid.extrudeLinear(target_wire, [], cq.Vector(0,0,-c['thickness']))
                if removed.cut(blank).Volume() > 0.0001:
                    raise ValueError(f'{ident}: diameter override crosses the outer boundary')
                opening_solids.append((ident, removed))
                remaining = solid.cut(removed)
                if len(remaining.Solids()) != 1:
                    raise ValueError(f'{ident}: diameter override would split the plate')
                feature = dict(id=ident, part=n, nominal=nominal, target=target,
                               center=[center.x, center.y], radius=(target-tool)/2,
                               tool=tool, size=nominal,
                               kind='bore' if is_bore else 'inner_circle')
                features.append(feature)
                (bores if is_bore else inner_paths).append(feature)
            else:
                size = contour_size(wire)
                tool = contour_tool(c, size)
                pts = adjusted_boundary = None
                enlargement = 0.0
                if tool == 5:
                    try:
                        pts = offset(wire, tool/2, False)
                        if not cutter_path_covers_boundary(
                                Polygon(wire_points(wire)), pts, tool/2):
                            pts = None
                            tool = 4
                    except ValueError:
                        tool = 4
                if pts is None:
                    pts, adjusted_boundary, enlargement = adjustable_inner_contour(
                        wire, tool/2)
                opening_wire = wire
                if adjusted_boundary is not None:
                    opening_wire = cq.Wire.makePolygon(
                        [cq.Vector(x, y, 0) for x, y in adjusted_boundary[:-1]],
                        close=True)
                removed = cq.Solid.extrudeLinear(
                    opening_wire, [], cq.Vector(0,0,-c['thickness']))
                if removed.cut(blank).Volume() > 0.0001:
                    raise ValueError(
                        f'{ident}: automatic cutter-clearance enlargement crosses the outer boundary')
                opening_solids.append((ident, removed))
                if signed_area(pts) < 0:
                    pts = list(reversed(pts))
                feature = dict(id=ident, part=n, nominal=None, target=None,
                               points=pts, kind='inner_contour', tool=tool, size=size,
                               source_boundary=wire_points(wire))
                if adjusted_boundary is not None:
                    feature.update(adjusted=True,
                                   original_boundary=wire_points(wire),
                                   adjusted_boundary=adjusted_boundary,
                                   enlargement_mm=enlargement)
                features.append(feature)
                inner_paths.append(feature)
        # Keep adjacent, aligned pieces of narrow lettering on one cutter. A
        # compact letter such as R can otherwise remain on 5 mm while the
        # neighboring letters correctly fall back to 4 mm.
        part_contours = [f for f in inner_paths
                         if f['part'] == n and f['kind'] == 'inner_contour']
        narrow = [f for f in part_contours
                  if f['tool'] == 4 and f.get('adjusted')]
        if c['material'] == 'aluminum' and narrow:
            for feature in part_contours:
                if feature['tool'] != 5:
                    continue
                source = Polygon(feature['source_boundary'])
                bounds = source.bounds
                grouped = False
                for neighbor in narrow:
                    other = Polygon(neighbor['source_boundary'])
                    ob = other.bounds
                    aligned = ((abs(bounds[0]-ob[0]) < 0.1 and
                                abs(bounds[2]-ob[2]) < 0.1) or
                               (abs(bounds[1]-ob[1]) < 0.1 and
                                abs(bounds[3]-ob[3]) < 0.1))
                    if aligned and source.distance(other) <= 5:
                        grouped = True
                        break
                if not grouped:
                    continue
                wire = cq.Wire.makePolygon(
                    [cq.Vector(x, y, 0)
                     for x, y in feature['source_boundary'][:-1]], close=True)
                pts, adjusted_boundary, enlargement = adjustable_inner_contour(
                    wire, 2)
                if signed_area(pts) < 0:
                    pts = list(reversed(pts))
                feature.update(tool=4, points=pts)
                if adjusted_boundary is not None:
                    feature.update(adjusted=True,
                                   original_boundary=feature['source_boundary'],
                                   adjusted_boundary=adjusted_boundary,
                                   enlargement_mm=enlargement)
                    opening_wire = cq.Wire.makePolygon(
                        [cq.Vector(x, y, 0)
                         for x, y in adjusted_boundary[:-1]], close=True)
                    removed = cq.Solid.extrudeLinear(
                        opening_wire, [], cq.Vector(0,0,-c['thickness']))
                    if removed.cut(blank).Volume() > 0.0001:
                        raise ValueError(
                            f'{feature["id"]}: automatic cutter-clearance '
                            'enlargement crosses the outer boundary')
                    opening_solids = [
                        (ident, removed) if ident == feature['id']
                        else (ident, opening)
                        for ident, opening in opening_solids]
        openings = [(ident, opening, opening.BoundingBox()) for ident, opening in opening_solids]
        for i, (ident, opening, a) in enumerate(openings):
            for other_id, other, b in openings[i+1:]:
                # Disjoint XY boxes prove separation without a costly kernel query.
                if (a.xmax + .0001 < b.xmin or b.xmax + .0001 < a.xmin or
                    a.ymax + .0001 < b.ymin or b.ymax + .0001 < a.ymin):
                    continue
                if opening.distance(other) < 0.0001:
                    raise ValueError(f'{ident} and {other_id}: target openings touch or overlap')
        if lightening['enabled']:
            added, volume, rib_info = rib_openings(n,solid,face,opening_solids,rib_anchors,c)
            lightening['skipped_regions'] += rib_info['skipped_regions']
            for reason,count in rib_info.get('skip_reasons',{}).items():
                lightening['skip_reasons'][reason]=lightening['skip_reasons'].get(reason,0)+count
            lightening['rib_lines'].extend(rib_info['lines'])
            lightening['web_edges'].extend(rib_info['web_edges'])
            lightening['web_nodes'].extend(rib_info['web_nodes'])
            metrics=rib_info['web_metrics']
            lightening['max_span_mm']=max(lightening['max_span_mm'],metrics['max_span_mm'])
            angle=metrics['minimum_angle_deg']
            if angle is not None:
                lightening['minimum_angle_deg']=(angle if lightening['minimum_angle_deg'] is None
                                                  else min(lightening['minimum_angle_deg'],angle))
            if metrics['all_bosses_redundant'] is False:
                lightening['all_bosses_redundant']=False
            for key in ('initial_edge_count','final_edge_count','pruned_edge_count','eligible_edge_count',
                        'triangle_cells','quad_cells','irregular_cells'):
                lightening[key]+=metrics.get(key,0)
            lightening['machinable_area_mm2']+=metrics.get('machinable_area_mm2',0.0)
            lightening['minimum_boss_edge_connectivity']=min(
                lightening['minimum_boss_edge_connectivity'],
                metrics.get('minimum_boss_edge_connectivity',2))
            lightening['minimum_bearing_spokes']=min(
                lightening['minimum_bearing_spokes'],
                metrics.get('minimum_bearing_spokes',c['bearing_spoke_count']))
            lightening['bearing_spoke_shortfalls'].extend(metrics.get('bearing_spoke_shortfalls',[]))
            lightening['minimum_star_spokes']=min(
                lightening['minimum_star_spokes'],
                metrics.get('minimum_star_spokes',c['bearing_spoke_count']))
            lightening['star_spoke_shortfalls'].extend(metrics.get('star_spoke_shortfalls',[]))
            lightening['star_spoke_counts'].extend(metrics.get('star_spoke_counts',[]))
            lightening['star_spoke_deviations'].extend(metrics.get('star_spoke_deviations',[]))
            lightening['ordinary_holes']+=metrics.get('ordinary_holes',0)
            lightening['ordinary_carrier_edges']+=metrics.get('ordinary_carrier_edges',0)
            lightening['pruning_local_optimal'] &= metrics.get('pruning_local_optimal',True)
        else:
            added, volume = [], 0.0
        features.extend(added)
        inner_paths.extend(added)
        lightening['count'] += len(added)
        lightening['removed_volume_mm3'] += volume
        lightening['original_volume_mm3'] += solid.Volume()
        lightening['parts'].append(dict(part=n,count=len(added),removed_volume_mm3=volume,
                                        max_span_mm=(rib_info['web_metrics']['max_span_mm']
                                                     if lightening['enabled'] else 0)))
    lightening['reduction_percent'] = 100*lightening['removed_volume_mm3']/lightening['original_volume_mm3']
    lightening['target_reached'] = lightening['reduction_percent']+1e-6 >= c['lightening_target_reduction']
    lightening['target_shortfall_percent'] = max(
        0.0,c['lightening_target_reduction']-lightening['reduction_percent'])
    if lightening['enabled']:
        c['web_edges']=lightening['web_edges']
        generated=[feature for feature in inner_paths if feature.get('generated')]
        spans=sorted(feature['span'] for feature in generated)
        lightening['median_span_mm']=spans[len(spans)//2] if spans else 0.0
        lightening['p95_span_mm']=(spans[min(len(spans)-1,math.ceil(len(spans)*.95)-1)]
                                   if spans else 0.0)
        fingerprint=json.dumps(dict(edges=[edge['points'] for edge in lightening['web_edges']],
                                    cells=[(feature['boundary'],feature['adaptive_span_mm'],feature['cell_kind'])
                                           for feature in generated]),
                               sort_keys=True,separators=(',',':'))
        lightening['design_hash']=hashlib.sha256(fingerprint.encode()).hexdigest()[:16]
        lightening['maximum_span_utilization']=(lightening['max_span_mm']/c['lightening_max_span']
                                                if c['lightening_max_span'] else 0.0)
    inner_paths.sort(key=lambda f: not f.get('generated', False))
    # Stable nearest-neighbor traversal reduces travel without changing operations.
    ordered = []
    current = (0, 0)
    while bores:
        f = min(bores, key=lambda f: math.dist(current, f['center']))
        bores.remove(f)
        ordered.append(f)
        current = f['center']
    adjusted_features = [f for f in inner_paths if f.get('adjusted')]
    return dict(source=Path(path).name, settings=c, stock=stock, features=features,
                outlines=outlines, bores=ordered, inner=inner_paths, outer=outer_paths, lightening=lightening,
                rib_anchors=rib_anchors,
                notes=[
                    (f'Lightening enabled: {lightening["count"]} through-cut openings; estimated {lightening["reduction_percent"]:.1f}% reduction from CAD plate mass. '
                     f'Target {c["lightening_target_reduction"]:g}% is {"reached" if lightening["target_reached"] else "not reached"} '
                     f'(shortfall {lightening["target_shortfall_percent"]:.1f} points); '
                     f'{"Balanced mixed-cell" if c["rib_layout_mode"]=="auto" else "Manual"} retained-rib layout; '
                     f'maximum finished opening span {lightening["max_span_mm"]:.1f}/{c["lightening_max_span"]:g} mm; '
                     f'ribs {c["lightening_rib"]:g}, border {c["lightening_border"]:g}, feature clearance {c["lightening_hole_clearance"]:g} mm.'
                     if lightening['enabled'] else 'Automatic lightening is off (aluminum only).'),
                    *(['Review every generated opening: borders, ribs and connectedness do not establish structural strength. '
                       'Bearing housings, fastener heads and load paths may need wider protected areas. '
                       'Generated openings are full-depth contours that leave loose slugs; retain or remove them safely.'] if lightening['enabled'] else []),
                    *([f'Retained ribs: keep {c["lightening_rib"]:g} mm ribs, {c["lightening_hole_clearance"]:g} mm around user-selected structural 4 mm holes and {c["lightening_bearing_clearance"]:g} mm around recognized bearing holes. '
                       f'{lightening["skipped_regions"]} regions were kept solid because they enclose an unconnected island, are too small, or cannot be machined reliably. '
                       'The span and redundant-attachment checks are geometric safeguards, not load analysis; review and edit the web before machining.']
                      if lightening['enabled'] else []),
                    *([f'{len(adjusted_features)} internal contours were enlarged by up to '
                       f'{max(f["enlargement_mm"] for f in adjusted_features):g} mm per side '
                       f'to admit the selected cutter; orange preview boundaries mark every adjustment.']
                      if adjusted_features else []),
                    (f'{c["material"].title()}: enter at final depth, then cut each contour once at constant Z.'
                     if c['material'] != 'aluminum' else
                    f'Aluminum: 4 mm contours use {c["aluminum_passes4"]} depth passes and '
                    f'5 mm contours use {c["aluminum_passes5"]}; each pass steps down, then cuts one constant-depth lap.'),
                    'Round holes up to nominal 5 mm use bores with the 4 mm cutter; all other cuts use 2D contours.',
                    'Wood and polycarbonate use 4 mm for every cut. Aluminum uses 4 mm for bores up to 5 mm and 5 mm for every larger contour, including bearing holes.',
                    'Contour size is nominal diameter for circles, otherwise the smaller XY bounding dimension.',
                    f'Clearance targets: nominal 4 mm screws to {c["screw_diameter"]:g} mm; nominal 14 mm bearings to {c["bearing_diameter"]:g} mm. Legacy 4.1/14.3 mm inputs remain supported.',
                    f'Cutting feeds: 4 mm bores {c["bore_feed4"]:g}, 4 mm contours {c["contour_feed4"]:g}, 5 mm contours {c["contour_feed5"]:g} mm/min. Helix feed is limited by entry feed; contour step-downs use the entry feed.',
                    f'Extra depth is {"enabled" if c["extra_depth_enabled"] else "disabled"}; final cutting depth {cutting_depth(c):.3f} mm.',
                    'G54 X0 Y0 = stock front-left; Z0 = stock top. Positive Y goes toward the back.',
                    f'Stock allowance: X +{c["stock_extra_x"]:g} mm total, Y +{c["stock_extra_y"]:g} mm total, centered on the layout.',
                    'Reduced stock allowances can put outer cutting moves outside the stock edges; check machine travel and screw positions.',
                    'Secure stock before boring; install holding screws during the spindle-off pause.',
                    'Retain every finished part through small holes; keep screws and heads clear of cutters and travel.',
                    'Contour-only cuts leave loose inner slugs. Secure or remove them appropriately.',
                    'Internal corners are limited by the radius of their selected cutter.',
                    'Clearance is above stock top; screw heads and fixtures must fit below it.',
                    'Feeds and RPM remain editable trial values, especially for aluminum; pass count does not establish suitable feeds.',
                    'G53 Z0 retract follows your sample. Verify machine Z0 is a clear retract position.',
                    f'T{int(c["tool4"])}/H{int(c["tool4"])} and T{int(c["tool5"])}/H{int(c["tool5"])} tool-table offsets: set each tool length before running its file.',
                    'No clamp, screw-head, holder, or machine-travel collision simulation is included.',
                ])


def fmt(n):
    if abs(n) < 0.0000005:
        n = 0
    return f'{n:.5f}'.rstrip('0').rstrip('.') or '0'


class Program:
    def __init__(self, c, tool, rpm, name):
        self.c = c
        self.tool = int(tool)
        self.rpm = int(rpm)
        self.lines = ['%', f'({name} - {c["material"].upper()} REVIEW COPY)',
                      '(G54 STOCK FRONT LEFT - Z ZERO STOCK TOP)',
                      f'(TOTAL STOCK ALLOWANCE X{fmt(c["stock_extra_x"])} Y{fmt(c["stock_extra_y"])} MM)',
                      '(VERIFY WORKHOLDING TOOL LENGTHS FEEDS AND MACHINE RETRACT)',
                      'G90 G94 G17 G91.1 G21', 'G40 G49 G80 G97', 'G54',
                      f'G53 G0 Z{fmt(c["machine_retract"])}',
                      f'T{self.tool} M6', f'G43 H{self.tool}',
                      f'G0 Z{fmt(c["clearance"])}',
                      f'S{self.rpm} M3', 'G64 P0.005 Q0.005']

    def add(self, line):
        self.lines.append(line)

    def start(self, point):
        self.add(f'G0 Z{fmt(self.c["clearance"])}')
        self.add(f'G0 X{fmt(point[0])} Y{fmt(point[1])}')
        self.add(f'G0 Z{fmt(self.c["approach"])}')
        self.add(f'G1 Z0 F{fmt(self.c["plunge"])}')

    def circle(self, f, pitch):
        x, y = f['center']
        r = f['radius']
        depth = cutting_depth(self.c)
        feed_setting = self.c['bore_feed4'] if f['kind'] == 'bore' else self.c[f'contour_feed{f["tool"]}']
        self.add(f'({"BORE" if f["kind"] == "bore" else "2D CONTOUR"} - {f["tool"]}MM CUTTER)')
        if f.get('generated'):
            self.add(f'({f["id"]} LIGHTENING THROUGH CUT DIAMETER {fmt(f["target"])} MM)')
        else:
            self.add(f'({f["id"]} CAD {fmt(f["nominal"])} TARGET {fmt(f["target"])} MM)')
        self.start((x+r, y))
        if f['kind'] != 'bore' and self.c['material'] != 'aluminum':
            self.add(f'(SINGLE FULL-DEPTH CONTOUR {fmt(depth)} MM)')
            self.add(f'G1 Z{fmt(-depth)} F{fmt(self.c["plunge"])}')
            for sign in (-1, 1):
                self.add(f'G3 X{fmt(x+sign*r)} Y{fmt(y)} I{fmt(sign*r)} J0 F{fmt(feed_setting)}')
            self.add(f'G0 Z{fmt(self.c["clearance"])}')
            return
        if f['kind'] != 'bore':
            passes = (int(self.c[f'aluminum_passes{f["tool"]}'])
                      if self.c['material'] == 'aluminum' else 1)
            for i in range(passes):
                level = depth * (i+1) / passes
                self.add(f'(CONTOUR DEPTH {fmt(level)} MM)')
                self.add(f'G1 Z{fmt(-level)} F{fmt(self.c["plunge"])}')
                for sign in (-1, 1):
                    self.add(f'G3 X{fmt(x+sign*r)} Y{fmt(y)} I{fmt(sign*r)} J0 F{fmt(feed_setting)}')
            self.add(f'G0 Z{fmt(self.c["clearance"])}')
            return

        previous = 0
        for level in [depth]:
            turns = max(1, math.ceil((level-previous)/pitch))
            half_drop = (level-previous) / (turns*2)
            arc_length = math.hypot(math.pi*r, half_drop)
            feed = min(feed_setting, self.c['plunge'] * arc_length/half_drop)
            for k in range(turns*2):
                right = k % 2 == 1
                self.add(f'G3 X{fmt(x+r if right else x-r)} Y{fmt(y)} '
                         f'I{fmt(r if right else -r)} J0 Z{fmt(-previous-(k+1)*half_drop)} F{fmt(feed)}')
            for sign in (-1, 1):
                self.add(f'G3 X{fmt(x+sign*r)} Y{fmt(y)} I{fmt(sign*r)} J0 F{fmt(feed_setting)}')
            previous = level
        self.add(f'G0 Z{fmt(self.c["clearance"])}')

    def contour(self, f, feed):
        points = f['points']
        if f.get('generated'):
            self.add(f'({f["id"]} AUTOMATIC RIB LIGHTENING THROUGH CUT SIZE {fmt(f["opening_size"])} CORNER R{fmt(f["corner_radius"])} MM)')
        self.add(f'(PART {f["part"]} {f["kind"].upper()})')
        if f.get('adjusted'):
            self.add(
                f'(ADJUSTED OPENING {f["id"]} ENLARGED '
                f'{fmt(f["enlargement_mm"])} MM PER SIDE)')
        self.start(points[0])
        depth = cutting_depth(self.c)
        if self.c['material'] != 'aluminum':
            self.add(f'(SINGLE FULL-DEPTH CONTOUR {fmt(depth)} MM)')
            self.add(f'G1 Z{fmt(-depth)} F{fmt(self.c["plunge"])}')
            for point in points[1:]:
                self.add(f'G1 X{fmt(point[0])} Y{fmt(point[1])} F{fmt(feed)}')
            self.add(f'G0 Z{fmt(self.c["clearance"])}')
            return
        passes = (int(self.c[f'aluminum_passes{f["tool"]}'])
                  if self.c['material'] == 'aluminum' else 1)
        for i in range(passes):
            level = depth * (i+1) / passes
            self.add(f'(CONTOUR DEPTH {fmt(level)} MM)')
            self.add(f'G1 Z{fmt(-level)} F{fmt(self.c["plunge"])}')
            for point in points[1:]:
                self.add(f'G1 X{fmt(point[0])} Y{fmt(point[1])} F{fmt(feed)}')
        self.add(f'G0 Z{fmt(self.c["clearance"])}')

    def pause(self):
        self.add('M5')
        self.add(f'G53 G0 Z{fmt(self.c["machine_retract"])}')
        self.add('(INSTALL HOLDING SCREWS - SECURE EACH PART - CLEAR ALL TOOLPATHS)')
        self.add('M0')
        self.add(f'G0 Z{fmt(self.c["clearance"])}')
        self.add(f'S{self.rpm} M3')

    def finish(self):
        self.add(f'G0 Z{fmt(self.c["clearance"])}')
        self.add('M5')
        self.add('M9')
        self.add(f'G53 G0 Z{fmt(self.c["machine_retract"])}')
        self.add('M30')
        self.add('%')
        return '\n'.join(self.lines)+'\n'


def generate(plan):
    c = plan['settings']
    stem = Path(plan['source']).stem.replace(' ', '_')
    files = {}
    for tool in (4, 5):
        inner = [f for f in plan['inner'] if f['tool'] == tool]
        outer = [f for f in plan['outer'] if f['tool'] == tool]
        bores = plan['bores'] if tool == 4 else []
        if not (bores or inner or outer):
            continue
        program = Program(c, c[f'tool{tool}'], c[f'rpm{tool}'], f'{tool}MM CUTS')
        if tool == 5 and files:
            program.add('(RUN AFTER 4MM FILE - SET THIS TOOL LENGTH - VERIFY HOLDING SCREWS)')
        for f in bores:
            program.circle(f, c['bore_pitch'])
        if bores and c['pause_after_bores']:
            program.pause()
        for f in inner:
            if f['kind'] == 'inner_circle':
                program.circle(f, cutting_depth(c))
            else:
                program.contour(f, c[f'contour_feed{tool}'])
        for f in outer:
            program.contour(f, c[f'contour_feed{tool}'])
        files[f'{stem}_{tool}mm_REVIEW.ngc'] = program.finish()
    return files


def export(path, destination, settings=None):
    plan = build_plan(path, settings)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    files = generate(plan)
    stem = Path(plan['source']).stem.replace(' ', '_')
    for tool in (4, 5):
        name = f'{stem}_{tool}mm_REVIEW.ngc'
        if name not in files:
            (destination/name).unlink(missing_ok=True)
    for name, content in files.items():
        (destination/name).write_text(content)
    (destination/'setup.json').write_text(json.dumps(plan, indent=2))
    return plan
