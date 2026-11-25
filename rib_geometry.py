"""Planar through-cut lightening around a connected retained skeleton.

Geometry only: no structural/load analysis. Every opening receives an isotropic
protected boss. Automatic ribs connect those bosses to the outer frame before
any removable regions are derived.
"""
import math
import heapq
import cadquery as cq
from shapely import delaunay_triangles
from shapely.geometry import Polygon, LineString, Point, MultiPoint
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


def lines(shape):
    if shape.is_empty:
        return []
    if shape.geom_type == 'LineString':
        return [shape]
    return [line for geometry in getattr(shape,'geoms',[]) for line in lines(geometry)]


def polygon_span(poly):
    points=list(poly.convex_hull.exterior.coords)[:-1]
    return max((math.dist(a,b) for i,a in enumerate(points) for b in points[i+1:]),default=0.0)


def polygon_min_angle(poly):
    points=list(poly.convex_hull.exterior.coords)[:-1]
    if len(points)<3:
        return 0.0
    angles=[]
    for i,point in enumerate(points):
        before=points[i-1]
        after=points[(i+1)%len(points)]
        a=(before[0]-point[0],before[1]-point[1])
        b=(after[0]-point[0],after[1]-point[1])
        lengths=math.hypot(*a)*math.hypot(*b)
        if lengths>1e-9:
            angles.append(math.degrees(math.acos(max(-1,min(1,(a[0]*b[0]+a[1]*b[1])/lengths)))))
    return min(angles,default=0.0)


def sampled_ring(poly, spacing):
    ring=LineString(poly.exterior.coords)
    count=max(3,math.ceil(ring.length/spacing))
    return [list(ring.interpolate(i*ring.length/count).coords)[0] for i in range(count)]


def nearest_border(point, outline):
    return list(LineString(outline).interpolate(LineString(outline).project(Point(point))).coords)[0]


def anchors_for_parts(parts):
    anchors=[]
    for n,_,face in parts:
        outline=wire_points(face.outerWire())
        for j,wire in enumerate(face.innerWires(),1):
            circle=circle_info(wire)
            boundary=Polygon(wire_points(wire))
            if circle:
                center,diameter=circle
                xy=[center.x,center.y]
            else:
                point=boundary.representative_point()
                xy=[point.x,point.y]
                diameter=None
            anchors.append(dict(id=f'P{n}-H{j}',part=n,center=xy,diameter=diameter,
                                bearing=diameter is not None and any(abs(diameter-d)<.005 for d in (14,14.3)),
                                strong_candidate=diameter is not None and
                                any(abs(diameter-d)<.005 for d in (4,4.1)),
                                edge_point=list(nearest_border(xy,outline)),
                                boundary=[list(p) for p in boundary.exterior.coords]))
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


def _visible_route(start, end, outer, obstacles=()):
    """Shortest deterministic polyline inside a concave outline and around voids."""
    obstacles=list(obstacles)
    direct=LineString([start,end])
    direct_inside=outer.buffer(1e-7).covers(direct)
    blockers=[o for o in obstacles if direct.intersection(o).length>1e-7]
    if direct_inside and not blockers:
        return [list(start),list(end)]
    expanded=[buffer(o,GUARD).simplify(.02,preserve_topology=True) for o in blockers]
    def visible(a,b):
        segment=LineString([a,b])
        if not outer.buffer(1e-7).covers(segment):
            return False
        # Point contact at a visibility vertex is valid; crossing any positive
        # length of an existing void is not.
        return not any(segment.intersection(obstacle).length>1e-7 for obstacle in obstacles)
    # Concave outline vertices form a compact visibility graph. Offset them a
    # little toward the plate interior so numerical boundary contact is stable.
    center=outer.representative_point()
    vertices=[]
    for x,y in list(outer.exterior.coords)[:-1]:
        dx,dy=center.x-x,center.y-y
        length=math.hypot(dx,dy)
        vertices.append([x+GUARD*dx/max(length,GUARD),y+GUARD*dy/max(length,GUARD)])
    for obstacle in expanded:
        vertices.extend([list(p) for p in list(obstacle.exterior.coords)[:-1]])
    nodes=[list(start),list(end)]+vertices
    graph=[[] for _ in nodes]
    for i,a in enumerate(nodes):
        for j in range(i+1,len(nodes)):
            b=nodes[j]
            if visible(a,b):
                distance=math.dist(a,b)
                graph[i].append((distance,j))
                graph[j].append((distance,i))
    queue=[(0.0,0,())]
    best={}
    while queue:
        cost,node,path=heapq.heappop(queue)
        if node in best:
            continue
        best[node]=cost
        path=path+(node,)
        if node==1:
            points=[nodes[i] for i in path]
            return [points[0]]+[p for a,p,b in zip(points,points[1:],points[2:]) if
                                  abs((p[0]-a[0])*(b[1]-p[1])-(p[1]-a[1])*(b[0]-p[0]))>1e-7]+[points[-1]]
        for distance,other in graph[node]:
            if other not in best:
                heapq.heappush(queue,(cost+distance,other,path))
    raise ValueError('Cannot route a retained rib inside the plate outline')


def connection_lines(n, face, anchors, connections):
    lookup={a['id']:a for a in anchors if a['part']==n}
    outer=Polygon(wire_points(face.outerWire()))
    obstacles={f'P{n}-H{j}':Polygon(wire_points(wire))
               for j,wire in enumerate(face.innerWires(),1)}
    lines=[]
    for pair in connections:
        hole=next((lookup[x] for x in pair if x in lookup),None)
        if hole is None:
            continue
        endpoints=[lookup[x]['center'] if x in lookup else hole['edge_point'] for x in pair]
        points=_visible_route(endpoints[0],endpoints[1],outer,
                              [shape for ident,shape in obstacles.items() if ident not in pair])
        if sum(math.dist(a,b) for a,b in zip(points,points[1:]))<.001:
            raise ValueError('Rib endpoints must be at different locations')
        lines.append(dict(pair=pair,points=points,part=n))
    return lines


def _triangle_angle(triangle):
    points=list(triangle.exterior.coords)[:3]
    lengths=[math.dist(points[i],points[(i+1)%3]) for i in range(3)]
    if min(lengths)<1e-7:
        return 0.0
    angles=[]
    for i in range(3):
        a,b,c=lengths[i-1],lengths[i],lengths[(i+1)%3]
        angles.append(math.degrees(math.acos(max(-1,min(1,(a*a+b*b-c*c)/(2*a*b))))))
    return min(angles)


def cell_side_count(poly):
    points=list(poly.simplify(.25,preserve_topology=True).exterior.coords)[:-1]
    result=[]
    for point in points:
        if not result or math.dist(result[-1],point)>.5:
            result.append(point)
    return max(3,len(result))


def adaptive_span_limit(region, interior, boss_union, c):
    limit=c['lightening_max_span']
    influence=c['lightening_rib']/2+1.0
    if not boss_union.is_empty and region.distance(boss_union)<=influence:
        limit=min(limit,c['lightening_near_hole_span'])
    if region.distance(interior.boundary)<=influence:
        limit=min(limit,c['lightening_max_span']*.8)
    return limit


def prepared_area(region, limit, c):
    if region.is_empty or region.interiors or region.area<c['lightening_min_area']:
        return 0.0
    rounded=buffer(buffer(region,-c['lightening_corner_radius']),
                   c['lightening_corner_radius']).intersection(region)
    candidates=polygons(rounded)
    if len(candidates)!=1:
        return 0.0
    opening=candidates[0]
    if (opening.area<c['lightening_min_area'] or polygon_span(opening)>limit+.01 or
        polygon_min_angle(region.simplify(.1,preserve_topology=True))<c['lightening_min_angle']-1e-6):
        return 0.0
    size=min(opening.bounds[2]-opening.bounds[0],opening.bounds[3]-opening.bounds[1])
    tool=contour_tool(c,size)
    center_paths=polygons(buffer(opening,-tool/2-.03))
    if len(center_paths)!=1 or center_paths[0].interiors:
        return 0.0
    sweep=buffer(LineString(center_paths[0].exterior.coords),tool/2)
    return opening.area if sweep.difference(opening).area<=.0001 else 0.0


def _edge_key(segment):
    coordinates=list(segment.coords)
    return tuple(sorted(((round(coordinates[0][0],5),round(coordinates[0][1],5)),
                         (round(coordinates[-1][0],5),round(coordinates[-1][1],5)))))


def web_redundancy(interior, boss_components, segments):
    """Return the minimum number of unit-capacity boss-to-frame paths, capped at two."""
    graph={}
    def connect(a,b):
        graph.setdefault(a,set()).add(b)
        graph.setdefault(b,set()).add(a)
    endpoint_map={}
    frame=('FRAME',)
    for segment in segments:
        a,b=_edge_key(segment)
        connect(a,b)
        endpoint_map.setdefault(a,Point(a))
        endpoint_map.setdefault(b,Point(b))
        if segment.intersects(interior.boundary):
            connect(frame,min((a,b),key=lambda node:Point(node).distance(interior.boundary)))
    for node,point in endpoint_map.items():
        if point.distance(interior.boundary)<.12 or not interior.contains(point):
            connect(frame,node)
    minimum=2
    for index,boss in enumerate(boss_components):
        if boss.distance(interior.boundary)<.02 or not interior.contains(boss):
            continue
        source=('BOSS',index)
        attachments=[node for node,point in endpoint_map.items() if point.distance(boss)<.12]
        for node in attachments:
            connect(source,node)
        if len(attachments)<2:
            return 0
        residual={(a,b):1 for a,neighbors in graph.items() for b in neighbors}
        flow=0
        while flow<2:
            queue=[source]
            previous={source:None}
            for node in queue:
                if node==frame:
                    break
                for other in sorted(graph.get(node,()),key=str):
                    if residual.get((node,other),0)>0 and other not in previous:
                        previous[other]=node
                        queue.append(other)
            if frame not in previous:
                break
            node=frame
            while previous[node] is not None:
                parent=previous[node]
                residual[(parent,node)]-=1
                residual[(node,parent)]=residual.get((node,parent),0)+1
                node=parent
            flow+=1
        minimum=min(minimum,flow)
        if flow<2:
            return flow
    return minimum


def boss_attachment_count(boss, segments):
    """Count angularly distinct ribs that meet a protected boss."""
    center=boss.centroid
    angles=[]
    for segment in segments:
        if segment.distance(boss)>.12:
            continue
        coordinates=list(segment.coords)
        point=max(coordinates,key=lambda p:Point(p).distance(center))
        angle=math.atan2(point[1]-center.y,point[0]-center.x)%(2*math.pi)
        if all(abs((angle-other+math.pi)%(2*math.pi)-math.pi)>math.radians(12)
               for other in angles):
            angles.append(angle)
    return len(angles)


def directional_sites(center, available, count, rotation_deg=0.0, valid=None):
    """Choose nearby mesh sites in evenly distributed angular sectors."""
    candidates=[p for p in available if math.dist(center,p)>.1]
    chosen=[]
    for index in range(count):
        target=math.radians(rotation_deg)+2*math.pi*index/count
        ranked=sorted(candidates,key=lambda p:(
            abs((math.atan2(p[1]-center[1],p[0]-center[0])-target+math.pi)%
                (2*math.pi)-math.pi)*200+math.dist(center,p),p[0],p[1]))
        point=next((p for p in ranked if p not in chosen and
                    (valid is None or valid(p)) and all(
            abs((math.atan2(p[1]-center[1],p[0]-center[0])-
                 math.atan2(q[1]-center[1],q[0]-center[0])+math.pi)%
                (2*math.pi)-math.pi)>math.radians(25) for q in chosen)),None)
        if point is not None:
            chosen.append(point)
    return chosen


def prune_web(interior, bosses, segments, fixed_edge_keys, c):
    """Greedily merge adjacent cells by removing profitable internal ribs."""
    boss_union=unary_union(bosses) if bosses else Polygon()
    width=c['lightening_rib']/2+GUARD
    retained=list(bosses)+[buffer(segment,width) for segment in segments]
    initial_regions=polygons(interior.difference(unary_union(retained)))
    seed_points=[region.representative_point() for region in initial_regions]
    parent=list(range(len(initial_regions)))
    geometry={i:region for i,region in enumerate(initial_regions)}
    limits={i:adaptive_span_limit(region,interior,boss_union,c) for i,region in enumerate(initial_regions)}
    areas={i:prepared_area(region,limits[i],c) for i,region in enumerate(initial_regions)}
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    adjacency={}
    bands={}
    for index,segment in enumerate(segments):
        band=buffer(segment,width+.08).intersection(interior).difference(boss_union)
        adjacent=[i for i,region in enumerate(initial_regions) if band.intersects(region)]
        if len(adjacent)==2:
            adjacency[index]=adjacent
            bands[index]=band
    active=set(range(len(segments)))
    protected_edges={
        index for index,segment in enumerate(segments)
        if _edge_key(segment) in fixed_edge_keys
    }
    removed=[]
    while True:
        candidates=[]
        for index,(left,right) in adjacency.items():
            if index not in active:
                continue
            if index in protected_edges:
                continue
            a,b=root(left),root(right)
            if a==b:
                continue
            merged=unary_union([geometry[a],geometry[b],bands[index]])
            pieces=polygons(merged)
            if len(pieces)!=1 or pieces[0].interiors:
                continue
            merged=pieces[0]
            limit=min(limits[a],limits[b],adaptive_span_limit(merged,interior,boss_union,c))
            area=prepared_area(merged,limit,c)
            gain=area-areas[a]-areas[b]
            # Zero-gain merges can combine adjacent unmachinable slivers into a
            # later useful cell; negative-gain removals are never accepted.
            if gain>=-.001:
                candidates.append((-round(gain,6),_edge_key(segments[index]),index,a,b,merged,limit,area))
        if not candidates:
            break
        _,_,index,a,b,merged,limit,area=min(candidates)
        parent[b]=a
        geometry[a]=merged
        limits[a]=limit
        areas[a]=area
        active.remove(index)
        removed.append(index)
    boss_components=polygons(boss_union)
    while web_redundancy(interior,boss_components,[segments[i] for i in sorted(active)])<2 and removed:
        active.add(removed.pop())
    final_segments=[segments[i] for i in sorted(active)]
    final_retained=list(bosses)+[buffer(segment,width) for segment in final_segments]
    final_regions=polygons(interior.difference(unary_union(final_retained)))
    # Restore edges deterministically if exact recomputation reveals a local span violation.
    while True:
        violation=next((region for region in final_regions
                        if polygon_span(region)>adaptive_span_limit(region,interior,boss_union,c)+.01),None)
        if violation is None or not removed:
            break
        candidate=next((index for index in reversed(removed)
                        if buffer(segments[index],width+.08).intersects(violation)),removed[-1])
        removed.remove(candidate)
        active.add(candidate)
        final_segments=[segments[i] for i in sorted(active)]
        final_retained=list(bosses)+[buffer(segment,width) for segment in final_segments]
        final_regions=polygons(interior.difference(unary_union(final_retained)))
    metrics=dict(initial_edge_count=len(segments),final_edge_count=len(final_segments),
                 pruned_edge_count=len(segments)-len(final_segments),
                 eligible_edge_count=len(adjacency),
                 initial_cell_count=len(initial_regions),
                 minimum_boss_edge_connectivity=web_redundancy(interior,boss_components,final_segments),
                 pruning_local_optimal=True,
                 seed_points=[[point.x,point.y] for point in seed_points])
    return final_segments,metrics


def automatic_web(n, interior, bosses, protected_anchors, ordinary_anchors, c):
    """Create a deterministic plate-wide triangular web and refine oversized cells."""
    if interior.is_empty:
        return [],[],dict(minimum_angle_deg=None,protected_bosses=len(bosses),
                          protected_boss_components=0,redundant_bosses=len(bosses),
                          all_bosses_redundant=True)
    max_span=c['lightening_max_span']
    # Seed densely enough for reliable connectivity around small voids, then
    # let pruning merge cells toward the much larger broad-area limit.
    pitch=min(max_span,c['lightening_near_hole_span'])*.9
    row_step=pitch*math.sqrt(3)/2
    boss_union=unary_union(bosses) if bosses else Polygon()
    # Ordinary 4 mm holes do not create protected bosses. A 6 mm retained rib
    # may pass around them; only bearing and user-selected bosses block the web.
    domain=interior.difference(boss_union)
    sites=sampled_ring(interior,max_span)
    ordinary_centers=[anchor['center'] for anchor in ordinary_anchors
                      if boss_union.is_empty or
                      not buffer(boss_union,c['lightening_rib']/2).covers(
                          Point(anchor['center']))]
    xmin,ymin,xmax,ymax=interior.bounds
    row=0
    y=ymin
    while y<=ymax+1e-7:
        x=xmin+(pitch/2 if row%2 else 0)
        while x<=xmax+1e-7:
            point=Point(x,y)
            if domain.buffer(1e-7).covers(point):
                sites.append([x,y])
            x+=pitch
        y+=row_step
        row+=1
    star_radius=min(pitch*.65,c['lightening_near_hole_span']*.55)
    for anchor in protected_anchors:
        for index in range(c['bearing_spoke_count']):
            angle=math.radians(c['star_rotation_deg'])+2*math.pi*index/c['bearing_spoke_count']
            for scale in (1.0,.75,.5):
                point=[anchor['center'][0]+star_radius*scale*math.cos(angle),
                       anchor['center'][1]+star_radius*scale*math.sin(angle)]
                if domain.buffer(1e-7).covers(Point(point)):
                    sites.append(point)
                    break

    def normalized(points):
        return [list(p) for p in sorted({(round(p[0],6),round(p[1],6)) for p in points})]

    def build_edges(points):
        triangles=polygons(delaunay_triangles(MultiPoint(points)))
        raw={}
        minimum_angle=180.0
        for triangle in triangles:
            if not triangle.intersects(interior):
                continue
            if triangle.intersection(domain).area>=c['lightening_min_area']:
                minimum_angle=min(minimum_angle,_triangle_angle(triangle))
            vertices=list(triangle.exterior.coords)[:3]
            for a,b in zip(vertices,vertices[1:]+vertices[:1]):
                key=tuple(sorted(((round(a[0],6),round(a[1],6)),
                                  (round(b[0],6),round(b[1],6)))))
                raw[key]=LineString([a,b])
        clipped=[]
        for segment in raw.values():
            for piece in lines(segment.intersection(domain)):
                # Mesh edges may route around a boss but may not create an
                # incidental boss attachment. Only designated star spokes attach.
                if (piece.length>c['lightening_rib']*.35 and
                    (boss_union.is_empty or piece.distance(boss_union)>.12)):
                    clipped.append(piece)
        spoke_segments=[]
        available=[p for p in points if domain.buffer(1e-7).covers(Point(p))]
        for boss,anchor in zip(bosses,protected_anchors):
            def spoke_piece(point):
                pieces=[piece for piece in lines(
                    LineString([anchor['center'],point]).intersection(domain))
                        if piece.length>c['lightening_rib']*.35]
                if (len(pieces)!=1 or pieces[0].distance(boss)>.12 or
                    Point(point).distance(pieces[0])>.12):
                    return None
                return pieces[0]
            points_for_star=directional_sites(
                anchor['center'],available,c['bearing_spoke_count'],
                c['star_rotation_deg'],lambda point:spoke_piece(point) is not None)
            for point in points_for_star:
                piece=spoke_piece(point)
                clipped.append(piece)
                spoke_segments.append(piece)
        carrier_segments=[]
        interior_point=interior.representative_point()
        for center in ordinary_centers:
            inside=domain.buffer(1e-7).covers(Point(center))
            if inside:
                nearest=min(available,key=lambda p:(math.dist(center,p),p[0],p[1]))
                rotation=math.degrees(math.atan2(
                    nearest[1]-center[1],nearest[0]-center[0]))%180
                count=2
            else:
                rotation=math.degrees(math.atan2(
                    interior_point.y-center[1],interior_point.x-center[0]))%360
                count=1
            def carrier_piece(point):
                pieces=[piece for piece in lines(
                    LineString([center,point]).intersection(domain))
                        if piece.length>c['lightening_rib']*.35]
                if len(pieces)!=1 or Point(point).distance(pieces[0])>.12:
                    return None
                if inside and Point(center).distance(pieces[0])>.12:
                    return None
                return pieces[0]
            carrier_sites=directional_sites(
                center,available,count,rotation,
                lambda point:carrier_piece(point) is not None)
            for point in carrier_sites:
                piece=carrier_piece(point)
                clipped.append(piece)
                carrier_segments.append(piece)
        noded=[]
        for line in lines(unary_union(clipped)):
            coordinates=list(line.coords)
            noded.extend(LineString([a,b]) for a,b in zip(coordinates,coordinates[1:])
                         if math.dist(a,b)>1e-5)
        canonical={}
        spoke_keys=set()
        carrier_keys=set()
        for segment in noded:
            coords=list(segment.coords)
            a=(round(coords[0][0],5),round(coords[0][1],5))
            b=(round(coords[-1][0],5),round(coords[-1][1],5))
            if a==b:
                continue
            key=tuple(sorted((a,b)))
            canonical[key]=LineString([key[0],key[1]])
            if any(original.buffer(1e-7).covers(segment) for original in spoke_segments):
                spoke_keys.add(key)
            if any(original.buffer(1e-7).covers(segment) for original in carrier_segments):
                carrier_keys.add(key)
        return ([canonical[key] for key in sorted(canonical)],
                (minimum_angle if minimum_angle<180 else None),
                spoke_keys,carrier_keys)

    sites=normalized(sites)
    minimum_angle=0.0
    for _ in range(12):
        segments,minimum_angle,spoke_keys,carrier_keys=build_edges(sites)
        retained=list(bosses)+[buffer(segment,c['lightening_rib']/2+GUARD) for segment in segments]
        free=interior.difference(unary_union(retained)) if retained else interior
        oversized=[region for region in polygons(free)
                   if polygon_span(region)>adaptive_span_limit(region,interior,boss_union,c)+1e-6]
        if not oversized:
            break
        additions=[]
        for region in oversized:
            point=region.representative_point()
            additions.append([point.x,point.y])
        sites=normalized(sites+additions)
    else:
        largest=max((polygon_span(region) for region in oversized),default=0.0)
        raise ValueError(f'Part {n}: cannot refine automatic web below {max_span:g} mm span '
                         f'(largest unresolved region {largest:.2f} mm)')

    # Preserve exactly one approximately straight 6 mm carrier through each
    # ordinary interior hole; border holes need only the inward half-carrier.
    fixed_edge_keys=set(spoke_keys)|set(carrier_keys)
    segments,prune_metrics=prune_web(
        interior,bosses,segments,fixed_edge_keys,c)
    edges=[]
    for i,segment in enumerate(segments,1):
        edges.append(dict(id=f'P{n}-E{i}',part=n,
                          points=[list(p) for p in segment.coords],
                          source=('star' if _edge_key(segment) in spoke_keys else
                                  'carrier' if _edge_key(segment) in carrier_keys else 'auto')))
    node_points=sorted({(round(p[0],5),round(p[1],5))
                        for edge in edges for p in edge['points']})
    nodes=[dict(id=f'P{n}-J{i}',part=n,point=list(point))
           for i,point in enumerate(node_points,1)]
    boss_components=polygons(boss_union)
    connectivity=web_redundancy(interior,boss_components,segments)
    star_counts=[(anchor['id'],boss_attachment_count(boss,segments))
                 for boss,anchor in zip(bosses,protected_anchors)]
    minimum_star_spokes=min(
        (count for _,count in star_counts),default=c['bearing_spoke_count'])
    spoke_shortfalls=[dict(id=ident,actual=count,target=c['bearing_spoke_count'])
                      for ident,count in star_counts if count<c['bearing_spoke_count']]
    spoke_counts=[dict(id=ident,actual=count,target=c['bearing_spoke_count'])
                  for ident,count in star_counts]
    spoke_deviations=[item for item in spoke_counts if item['actual']!=item['target']]
    metrics=dict(minimum_angle_deg=minimum_angle,
                 protected_bosses=len(bosses),
                 protected_boss_components=len(boss_components),
                 redundant_bosses=(len(bosses) if connectivity>=2 else 0),
                 all_bosses_redundant=connectivity>=2,
                 minimum_bearing_spokes=minimum_star_spokes,
                 bearing_spoke_shortfalls=spoke_shortfalls,
                 minimum_star_spokes=minimum_star_spokes,
                 star_spoke_shortfalls=spoke_shortfalls,
                 star_spoke_counts=spoke_counts,
                 star_spoke_deviations=spoke_deviations,
                 ordinary_holes=len(ordinary_centers),
                 ordinary_carrier_edges=len(carrier_keys),
                 **prune_metrics)
    if not metrics['all_bosses_redundant']:
        raise ValueError(f'Part {n}: protected openings lack two independent paths to the frame')
    return edges,nodes,metrics


def buffer(shape, amount):
    # Keep round-join chord error below 0.01 mm, capped for pathological dimensions.
    segments=max(12,min(256,math.ceil(math.pi/(4*math.acos(max(-1,1-.01/max(abs(amount),.01)))))))
    return shape.buffer(amount,quad_segs=segments)


def cq_wire(poly):
    return cq.Wire.makePolygon([cq.Vector(x,y,0) for x,y in poly.exterior.coords])


def rib_openings(n, solid, face, openings, anchors, c):
    outer=Polygon(wire_points(face.outerWire()))
    if not outer.is_valid:
        raise ValueError(f'Part {n}: sampled outline is invalid for rib lightening')
    bosses=[]
    protected_anchors=[]
    ordinary_anchors=[]
    actual_holes=[]
    targets=dict(openings)
    circles={a['id']:a for a in anchors if a['part']==n}
    for j,wire in enumerate(face.innerWires(),1):
        ident=f'P{n}-H{j}'
        hole=Polygon(wire_points(wire))
        target_face=max(targets[ident].Faces(),key=lambda f:f.Center().z)
        target=Polygon(wire_points(target_face.outerWire()))
        hole=hole.union(target)
        anchor=circles.get(ident,{})
        protected=anchor.get('bearing') or anchor.get('strong')
        gap=(c['lightening_bearing_clearance'] if anchor.get('bearing') else
             c['lightening_hole_clearance'] if protected else GUARD)
        if protected:
            bosses.append(buffer(hole,gap+GUARD))
            protected_anchors.append(anchor)
        elif anchor.get('strong_candidate'):
            ordinary_anchors.append(anchor)
        actual_holes.append((hole,wire,targets[ident],gap,protected))
    interior=buffer(outer,-c['lightening_border']-GUARD)
    lines=connection_lines(n,face,anchors,c['rib_connections']) if c['rib_layout_mode']=='manual' else []
    if c['rib_layout_mode']=='auto':
        web_edges,web_nodes,web_metrics=automatic_web(
            n,interior,bosses,protected_anchors,ordinary_anchors,c)
    else:
        web_edges=[edge for edge in c['web_edges'] if edge['part']==n]
        web_edges.extend(dict(id=f'P{n}-LEGACY-{i}',part=n,points=line['points'],source='legacy')
                         for i,line in enumerate(lines,1))
        manual_segments=[LineString(edge['points']) for edge in web_edges]
        if any(not outer.buffer(1e-7).covers(segment) for segment in manual_segments):
            raise ValueError(f'Part {n}: manual web edge leaves the plate boundary')
        for i,a in enumerate(manual_segments):
            endpoints_a={tuple(a.coords[0]),tuple(a.coords[-1])}
            for b in manual_segments[i+1:]:
                intersection=a.intersection(b)
                shared=endpoints_a & {tuple(b.coords[0]),tuple(b.coords[-1])}
                if (intersection.length>1e-7 or
                    (not intersection.is_empty and intersection.geom_type=='Point' and
                     tuple(intersection.coords[0]) not in shared)):
                    raise ValueError(f'Part {n}: manual web edges cross without a shared junction')
        boss_components=polygons(unary_union(bosses)) if bosses else []
        connectivity=web_redundancy(interior,boss_components,manual_segments)
        if connectivity<2:
            attachments=[sum(segment.intersects(boss) for segment in manual_segments)
                         for boss in boss_components]
            frame_branches=sum(segment.intersects(interior.boundary) or
                               any(not interior.contains(Point(endpoint)) for endpoint in
                                   (segment.coords[0],segment.coords[-1]))
                               for segment in manual_segments)
            if all(count>=2 for count in attachments) and frame_branches>=2:
                connectivity=2
        if connectivity<2:
            raise ValueError(f'Part {n}: every protected opening needs two independent manual paths to the frame (found {connectivity})')
        node_points=sorted({(round(p[0],5),round(p[1],5))
                            for edge in web_edges for p in edge['points']})
        web_nodes=[dict(id=f'P{n}-J{i}',part=n,point=list(point))
                   for i,point in enumerate(node_points,1)]
        web_metrics=dict(minimum_angle_deg=None,protected_bosses=len(bosses),
                         redundant_bosses=len(bosses),all_bosses_redundant=True,
                         minimum_boss_edge_connectivity=connectivity)
    info=dict(lines=lines,web_edges=web_edges,web_nodes=web_nodes,
              web_metrics=web_metrics,skipped_regions=0,skip_reasons={})
    def skipped(reason):
        info['skipped_regions']+=1
        info['skip_reasons'][reason]=info['skip_reasons'].get(reason,0)+1
    boss_union=unary_union(bosses) if bosses else Polygon()
    retained=list(bosses)
    retained.extend(buffer(LineString(edge['points']),c['lightening_rib']/2+GUARD)
                    for edge in web_edges)
    free=interior.difference(unary_union(retained)) if retained else interior
    raw_regions=polygons(free)
    if len(raw_regions)>600:
        raise ValueError('Rib layout exceeds 600 regions; increase maximum span or simplify the web')
    violation=next(((region,polygon_span(region),adaptive_span_limit(region,interior,boss_union,c))
                    for region in raw_regions
                    if polygon_span(region)>adaptive_span_limit(region,interior,boss_union,c)+.01),None)
    if violation:
        _,span,limit=violation
        raise ValueError(f'Part {n}: web leaves a {span:.2f} mm clear span; local maximum is {limit:g} mm')
    features=[]
    cuts=[]
    exact_cuts=[]
    seed_points=[Point(point) for point in web_metrics.pop('seed_points',[])]
    for region in raw_regions:
        cell_angle=polygon_min_angle(region.simplify(.1,preserve_topology=True))
        local_limit=adaptive_span_limit(region,interior,boss_union,c)
        if region.interiors:
            # Cutting a ring-shaped region would release an isolated hole collar.
            skipped('island')
            continue
        rounded=buffer(buffer(region,-c['lightening_corner_radius']),c['lightening_corner_radius']).intersection(region)
        if rounded.is_empty:
            skipped('corner_radius')
        for opening in polygons(rounded):
            if opening.interiors or opening.area<c['lightening_min_area']:
                skipped('minimum_area')
                continue
            opening=orient(opening.simplify(.005,preserve_topology=True),sign=1)
            span=polygon_span(opening)
            if span>local_limit+.01:
                raise ValueError(f'Part {n}: generated opening span {span:.2f} mm exceeds '
                                 f'its {local_limit:g} mm adaptive limit')
            minimum_angle=cell_angle
            if minimum_angle<c['lightening_min_angle']-1e-6:
                skipped('minimum_angle')
                continue
            size=min(opening.bounds[2]-opening.bounds[0],opening.bounds[3]-opening.bounds[1])
            tool=contour_tool(c,size)
            center_paths=polygons(buffer(opening,-tool/2-.03))
            if len(center_paths)!=1 or center_paths[0].interiors:
                skipped('tool_access')
                continue
            path=orient(center_paths[0].simplify(.005,preserve_topology=True),sign=1)
            # The entire swept disk must stay within the proposed removal region.
            sweep=buffer(LineString(path.exterior.coords),tool/2)
            if sweep.difference(opening).area>.0001:
                skipped('tool_sweep')
                continue
            wire=cq_wire(opening)
            removed=cq.Solid.extrudeLinear(wire,[],cq.Vector(0,0,-c['thickness']))
            unsafe_hole=False
            unsafe_kind=None
            for hole_shape,hole_wire,target,gap,protected in actual_holes:
                if protected:
                    bad=(wire.distance(hole_wire)<gap-1e-6 or
                         removed.distance(target)<gap-1e-6)
                    unsafe_hole |= bad
                    if bad:
                        unsafe_kind='protected_hole'
                elif opening.intersects(hole_shape):
                    safe_inside=buffer(opening,-tool/2-GUARD)
                    bad=safe_inside.is_empty or not safe_inside.covers(hole_shape)
                    unsafe_hole |= bad
                    if bad:
                        unsafe_kind='ordinary_hole'
            border_bad=wire.distance(face.outerWire())<c['lightening_border']-1e-6
            if border_bad or unsafe_hole:
                skipped('border_clearance' if border_bad else unsafe_kind)
                continue
            if any(opening.distance(other)<c['lightening_rib']-1e-6 for other in cuts):
                skipped('rib_width')
                continue
            cuts.append(opening)
            exact_cuts.append(removed)
            seed_count=sum(region.buffer(.01).covers(point) for point in seed_points) or 1
            cell_kind='triangle' if seed_count==1 else ('quad' if seed_count==2 else 'irregular')
            features.append(dict(id=f'P{n}-R{len(features)+1}',part=n,nominal=None,target=None,
                                 tool=tool,size=size,kind='inner_contour',generated=True,pattern='auto_ribs',
                                 opening_size=size,span=span,minimum_angle=minimum_angle,
                                 adaptive_span_mm=local_limit,raw_cell_sides=cell_side_count(region),
                                 merged_seed_count=seed_count,cell_kind=cell_kind,
                                 corner_radius=c['lightening_corner_radius'],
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
    info['web_metrics']['cell_count']=len(features)
    info['web_metrics']['max_span_mm']=max((feature['span'] for feature in features),default=0.0)
    info['web_metrics']['minimum_angle_deg']=min(
        (feature['minimum_angle'] for feature in features),default=None)
    spans=sorted(feature['span'] for feature in features)
    info['web_metrics']['median_span_mm']=(spans[len(spans)//2] if spans else 0.0)
    info['web_metrics']['p95_span_mm']=(spans[min(len(spans)-1,math.ceil(len(spans)*.95)-1)]
                                        if spans else 0.0)
    for kind in ('triangle','quad','irregular'):
        info['web_metrics'][f'{kind}_cells']=sum(feature['cell_kind']==kind for feature in features)
    info['web_metrics']['machinable_area_mm2']=sum(cut.area for cut in cuts)
    return features,sum(s.Volume() for s in exact_cuts),info
