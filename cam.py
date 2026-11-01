"""Small, deterministic CAM for flat, constant-thickness STEP plates. Millimeters."""
from __future__ import annotations

import json
import math
from pathlib import Path
import cadquery as cq


DEFAULTS = dict(
    material='wood', extra_depth_enabled=True, aluminum_passes=4,
    thickness=3.175, stock_extra_x=25.4, stock_extra_y=25.4,
    breakthrough=0.20, clearance=15.0,
    approach=1.0, bore_feed4=1524.0, contour_feed4=1524.0, contour_feed5=1000.0, plunge=300.0,
    rpm4=22000, rpm5=22000, tool4=1, tool5=2,
    screw_diameter=4.24, bearing_diameter=14.3, bore_pitch=0.143,
    pause_after_bores=True, machine_retract=0.0,
)


def config(values=None):
    values = dict(values or {})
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
        if k == 'material':
            if v not in ('wood', 'aluminum'):
                raise ValueError('Material must be wood or aluminum')
            continue
        if k in ('pause_after_bores', 'extra_depth_enabled'):
            if not isinstance(v, bool):
                raise ValueError(f'{k} must be true or false')
            continue
        label = {'stock_extra_x':'Extra stock X', 'stock_extra_y':'Extra stock Y'}.get(k,k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f'{label} must be a finite number')
        if k in ('stock_extra_x', 'stock_extra_y') and v < 0:
            raise ValueError(f'{label} must be zero or positive')
        if k not in ('machine_retract', 'breakthrough', 'stock_extra_x', 'stock_extra_y') and v <= 0:
            raise ValueError(f'{k} must be positive')
    if abs(c['thickness'] - 3.175) > 1e-8:
        raise ValueError('This version supports 1/8 inch stock only')
    if not 0 <= c['breakthrough'] <= 1:
        raise ValueError('Breakthrough must be between 0 and 1 mm')
    if c['clearance'] <= c['approach']:
        raise ValueError('Clearance must be above approach height')
    for k in ('rpm4', 'rpm5', 'tool4', 'tool5', 'aluminum_passes'):
        if int(c[k]) != c[k]:
            raise ValueError(f'{k} must be an integer')
    if c['tool4'] == c['tool5']:
        raise ValueError('Use distinct tool numbers for the two cutters')
    if c['aluminum_passes'] > 50:
        raise ValueError('Use at most 50 aluminum contour passes')
    return c


def cutting_depth(c):
    return c['thickness'] + (c['breakthrough'] if c['extra_depth_enabled'] else 0)


def contour_tool(c, size):
    # Exactly 18 mm uses the large-contour rule. The tolerance absorbs STEP noise.
    return 5 if c['material'] == 'aluminum' and size >= 18 - 1e-6 else 4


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
    """Choose offset by enclosed area, independent of STEP wire orientation."""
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
    if len(candidates) != 1:
        raise ValueError('Contour cannot be offset reliably for this cutter; narrow or split feature')
    return candidates[0]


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


def load_model(path, c):
    model = cq.importers.importStep(str(path)).val()
    solids = model.Solids()
    if not solids or any(not s.isValid() for s in solids):
        raise ValueError('STEP must contain valid solid plate parts')
    b = model.BoundingBox()
    rotated = b.xlen > b.ylen + 1e-6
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
            raise ValueError('All parts must be flat in XY, share a top plane, and be 3.175 mm thick')
        faces = []
        for face in solid.Faces():
            if face.geomType() == 'PLANE':
                fb = face.BoundingBox()
                if abs(fb.zmin) < 0.005 and abs(fb.zmax) < 0.005:
                    faces.append(face)
        if len(faces) != 1:
            raise ValueError('Each plate needs one continuous, flat top face')
        top = faces[0]
        if any(e.geomType() not in ('LINE', 'CIRCLE') for w in top.Wires() for e in w.Edges()):
            raise ValueError('Version 1 supports straight and circular edges; spline edges are unsupported')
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
    features = []
    outlines = []
    outer_paths = []
    bores = []
    inner_paths = []
    for n, solid, face in parts:
        opening_solids = []
        blank = cq.Solid.extrudeLinear(face.outerWire(), [], cq.Vector(0,0,-c['thickness']))
        outlines.append(dict(part=n, outer=wire_points(face.outerWire()),
                             inner=[wire_points(w) for w in face.innerWires()]))
        size = contour_size(face.outerWire())
        tool = contour_tool(c, size)
        op = wire_points(offset(face.outerWire(), tool/2, True))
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
                opening_solids.append((ident, cq.Solid.extrudeLinear(wire, [], cq.Vector(0,0,-c['thickness']))))
                size = contour_size(wire)
                tool = contour_tool(c, size)
                pts = wire_points(offset(wire, tool/2, False))
                if signed_area(pts) < 0:
                    pts = list(reversed(pts))
                feature = dict(id=ident, part=n, nominal=None, target=None,
                               points=pts, kind='inner_contour', tool=tool, size=size)
                features.append(feature)
                inner_paths.append(feature)
        openings = [(ident, opening, opening.BoundingBox()) for ident, opening in opening_solids]
        for i, (ident, opening, a) in enumerate(openings):
            for other_id, other, b in openings[i+1:]:
                # Disjoint XY boxes prove separation without a costly kernel query.
                if (a.xmax + .0001 < b.xmin or b.xmax + .0001 < a.xmin or
                    a.ymax + .0001 < b.ymin or b.ymax + .0001 < a.ymin):
                    continue
                if opening.distance(other) < 0.0001:
                    raise ValueError(f'{ident} and {other_id}: target openings touch or overlap')
    # Stable nearest-neighbor traversal reduces travel without changing operations.
    ordered = []
    current = (0, 0)
    while bores:
        f = min(bores, key=lambda f: math.dist(current, f['center']))
        bores.remove(f)
        ordered.append(f)
        current = f['center']
    return dict(source=Path(path).name, settings=c, stock=stock, features=features,
                outlines=outlines, bores=ordered, inner=inner_paths, outer=outer_paths,
                notes=[
                    ('Wood: enter at final depth, then cut each contour once at constant Z.'
                     if c['material'] == 'wood' else
                     f'Aluminum: contours use {c["aluminum_passes"]} depth passes with ramp entry and finishing laps.'),
                    'Round holes up to nominal 5 mm use bores with the 4 mm cutter; all other cuts use 2D contours.',
                    'Wood uses 4 mm for every cut. Aluminum contours below 18 mm use 4 mm; 18 mm and larger use 5 mm.',
                    'Contour size is nominal diameter for circles, otherwise the smaller XY bounding dimension.',
                    f'Clearance targets: nominal 4 mm screws to {c["screw_diameter"]:g} mm; nominal 14 mm bearings to {c["bearing_diameter"]:g} mm. Legacy 4.1/14.3 mm inputs remain supported.',
                    f'Cutting feeds: 4 mm bores {c["bore_feed4"]:g}, 4 mm contours {c["contour_feed4"]:g}, 5 mm contours {c["contour_feed5"]:g} mm/min. Helix and ramp feeds are limited by entry feed.',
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
        self.add(f'({f["id"]} CAD {fmt(f["nominal"])} TARGET {fmt(f["target"])} MM)')
        self.start((x+r, y))
        if f['kind'] != 'bore' and self.c['material'] == 'wood':
            self.add(f'(SINGLE FULL-DEPTH CONTOUR {fmt(depth)} MM)')
            self.add(f'G1 Z{fmt(-depth)} F{fmt(self.c["plunge"])}')
            for sign in (-1, 1):
                self.add(f'G3 X{fmt(x+sign*r)} Y{fmt(y)} I{fmt(sign*r)} J0 F{fmt(feed_setting)}')
            self.add(f'G0 Z{fmt(self.c["clearance"])}')
            return
        if f['kind'] == 'bore':
            levels = [depth]
        else:
            passes = int(self.c['aluminum_passes']) if self.c['material'] == 'aluminum' else 1
            levels = [depth * (i+1)/passes for i in range(passes)]
        previous = 0
        for level in levels:
            turns = max(1, math.ceil((level-previous)/pitch))
            half_drop = (level-previous) / (turns*2)
            arc_length = math.hypot(math.pi*r, half_drop)
            feed = min(feed_setting, self.c['plunge'] * arc_length/half_drop)
            if f['kind'] != 'bore':
                self.add(f'(CONTOUR DEPTH {fmt(level)} MM)')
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
        self.add(f'(PART {f["part"]} {f["kind"].upper()})')
        self.start(points[0])
        lengths = [math.dist(a,b) for a,b in zip(points, points[1:])]
        total = sum(lengths)
        depth = cutting_depth(self.c)
        if self.c['material'] == 'wood':
            self.add(f'(SINGLE FULL-DEPTH CONTOUR {fmt(depth)} MM)')
            self.add(f'G1 Z{fmt(-depth)} F{fmt(self.c["plunge"])}')
            for point in points[1:]:
                self.add(f'G1 X{fmt(point[0])} Y{fmt(point[1])} F{fmt(feed)}')
            self.add(f'G0 Z{fmt(self.c["clearance"])}')
            return
        passes = int(self.c['aluminum_passes']) if self.c['material'] == 'aluminum' else 1
        for i in range(passes):
            previous = depth*i/passes
            stepdown = depth/passes
            self.add(f'(CONTOUR DEPTH {fmt(previous+stepdown)} MM)')
            travelled = 0
            ramp_feed = min(feed, self.c['plunge'] * math.hypot(total,stepdown)/stepdown)
            for b, length in zip(points[1:], lengths):
                travelled += length
                self.add(f'G1 X{fmt(b[0])} Y{fmt(b[1])} Z{fmt(-previous-stepdown*travelled/total)} F{fmt(ramp_feed)}')
            for p in points[1:]:
                self.add(f'G1 X{fmt(p[0])} Y{fmt(p[1])} F{fmt(feed)}')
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
