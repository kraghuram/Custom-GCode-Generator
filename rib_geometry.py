"""Planar through-cut lightening around user-defined retained ribs.

Geometry only: no structural/load analysis. A small inward guard covers sampled
CAD chords. Kernel checks reject openings violating the actual CAD boundaries.
"""
import math
import cadquery as cq
from shapely.geometry import Polygon, LineString, Point
from shapely.ops import unary_union
from shapely.geometry.polygon import orient

from cam import circle_info, wire_points, contour_tool

GUARD = .06  # More than the CAD sampling and toolpath simplification tolerances.


def polygons(shape):
    if shape.is_empty:
        return []
    if shape.geom_type == 'Polygon':
        return [shape]
    return [p for g in getattr(shape,'geoms',[]) for p in polygons(g)]


def nearest_border(point, outline):
    return list(LineString(outline).interpolate(LineString(outline).project(Point(point))).coords)[0]


def anchors_for_parts(parts):
    anchors=[]
    for n,_,face in parts:
        outline=wire_points(face.outerWire())
        for j,wire in enumerate(face.innerWires(),1):
            circle=circle_info(wire)
            if circle:
                center,diameter=circle
                xy=[center.x,center.y]
                anchors.append(dict(id=f'P{n}-H{j}',part=n,center=xy,diameter=diameter,
                                    bearing=any(abs(diameter-d)<.005 for d in (14,14.3)),
                                    edge_point=list(nearest_border(xy,outline))))
    return anchors


def validate_connections(connections, anchors):
    lookup={a['id']:a for a in anchors}
    for a,b in connections:
        hole=lookup.get(a) or lookup.get(b)
        if hole is None:
            raise ValueError(f'Unknown rib anchor: {a} / {b}; reload the STEP and redraw ribs')
        for name in (a,b):
            if name==f'P{hole["part"]}-EDGE':
                continue
            if name not in lookup:
                raise ValueError(f'Unknown rib anchor: {name}; reload the STEP and redraw ribs')
            if lookup[name]['part']!=hole['part']:
                raise ValueError('Ribs must connect holes on the same plate')


def connection_lines(n, anchors, connections):
    lookup={a['id']:a for a in anchors if a['part']==n}
    lines=[]
    for pair in connections:
        hole=next((lookup[x] for x in pair if x in lookup),None)
        if hole is None:
            continue
        points=[lookup[x]['center'] if x in lookup else hole['edge_point'] for x in pair]
        if math.dist(*points)<.001:
            raise ValueError('Rib endpoints must be at different locations')
        lines.append(dict(pair=pair,points=points,part=n))
    return lines


def buffer(shape, amount):
    # Keep round-join chord error below 0.01 mm, capped for pathological dimensions.
    segments=max(12,min(256,math.ceil(math.pi/(4*math.acos(max(-1,1-.01/max(abs(amount),.01)))))))
    return shape.buffer(amount,quad_segs=segments)


def cq_wire(poly):
    return cq.Wire.makePolygon([cq.Vector(x,y,0) for x,y in poly.exterior.coords])


def rib_openings(n, solid, face, openings, anchors, c):
    lines=connection_lines(n,anchors,c['rib_connections'])
    info=dict(lines=lines,skipped_regions=0)
    outer=Polygon(wire_points(face.outerWire()))
    if not outer.is_valid:
        raise ValueError(f'Part {n}: sampled outline is invalid for rib lightening')
    protected=[]
    actual_holes=[]
    targets=dict(openings)
    circles={a['id']:a for a in anchors if a['part']==n}
    for j,wire in enumerate(face.innerWires(),1):
        ident=f'P{n}-H{j}'
        hole=Polygon(wire_points(wire))
        target_face=max(targets[ident].Faces(),key=lambda f:f.Center().z)
        target=Polygon(wire_points(target_face.outerWire()))
        hole=hole.union(target)
        gap=c['lightening_bearing_clearance'] if circles.get(ident,{}).get('bearing') else c['lightening_hole_clearance']
        protected.append(buffer(hole,gap+GUARD))
        actual_holes.append((wire,targets[ident],gap))
    protected.extend(buffer(LineString(line['points']),c['lightening_rib']/2+GUARD) for line in lines)
    interior=buffer(outer,-c['lightening_border']-GUARD)
    free=interior.difference(unary_union(protected)) if protected else interior
    raw_regions=polygons(free)
    if len(raw_regions)>200:
        raise ValueError('Rib layout exceeds 200 regions; simplify the rib connections')
    features=[]
    cuts=[]
    exact_cuts=[]
    for region in raw_regions:
        if region.interiors:
            # Cutting a ring-shaped region would release an isolated hole collar.
            info['skipped_regions']+=1
            continue
        rounded=buffer(buffer(region,-c['lightening_corner_radius']),c['lightening_corner_radius']).intersection(region)
        if rounded.is_empty:
            info['skipped_regions']+=1
        for opening in polygons(rounded):
            if opening.interiors or opening.area<c['lightening_min_area']:
                info['skipped_regions']+=1
                continue
            opening=orient(opening.simplify(.005,preserve_topology=True),sign=1)
            size=min(opening.bounds[2]-opening.bounds[0],opening.bounds[3]-opening.bounds[1])
            tool=contour_tool(c,size)
            center_paths=polygons(buffer(opening,-tool/2-.03))
            if len(center_paths)!=1 or center_paths[0].interiors:
                info['skipped_regions']+=1
                continue
            path=orient(center_paths[0].simplify(.005,preserve_topology=True),sign=1)
            # The entire swept disk must stay within the proposed removal region.
            sweep=buffer(LineString(path.exterior.coords),tool/2)
            if sweep.difference(opening).area>.0001:
                info['skipped_regions']+=1
                continue
            wire=cq_wire(opening)
            removed=cq.Solid.extrudeLinear(wire,[],cq.Vector(0,0,-c['thickness']))
            if (removed.cut(solid).Volume()>.0001 or
                wire.distance(face.outerWire())<c['lightening_border']-1e-6 or
                any(wire.distance(w)<gap-1e-6 or removed.distance(target)<gap-1e-6
                    for w,target,gap in actual_holes)):
                info['skipped_regions']+=1
                continue
            if any(opening.distance(other)<c['lightening_rib']-1e-6 for other in cuts):
                info['skipped_regions']+=1
                continue
            cuts.append(opening)
            exact_cuts.append(removed)
            features.append(dict(id=f'P{n}-R{len(features)+1}',part=n,nominal=None,target=None,
                                 tool=tool,size=size,kind='inner_contour',generated=True,pattern='custom_ribs',
                                 opening_size=size,corner_radius=c['lightening_corner_radius'],
                                 boundary=[list(p) for p in opening.exterior.coords],
                                 points=[list(p) for p in path.exterior.coords]))
    if cuts:
        cad_holes=[Polygon(wire_points(w)) for w in face.innerWires()]
        target_holes=[Polygon(wire_points(max(s.Faces(),key=lambda f:f.Center().z).outerWire())) for _,s in openings]
        remaining=outer.difference(unary_union(cad_holes+target_holes+cuts))
        if not remaining.is_valid or len(polygons(remaining))!=1:
            raise ValueError(f'Part {n}: proposed rib cuts disconnect the plate; add connections or increase protection')
        # Confirm against the actual STEP solid, not only the sampled 2D layout.
        remaining_cad=solid.cut(cq.Compound.makeCompound(exact_cuts+[s for _,s in openings]))
        if not remaining_cad.isValid() or len(remaining_cad.Solids())!=1:
            raise ValueError(f'Part {n}: rib cuts do not leave one valid CAD solid; add connections or increase protection')
    return features,sum(s.Volume() for s in exact_cuts),info
