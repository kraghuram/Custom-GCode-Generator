"""Parametric prototype; millimeters. Run with CadQuery 2.x and matplotlib.

Example: .venv/bin/python designs/dwe7485-dust-elbow/build_elbow.py --port-od 63.5
The port dimension is an assumption, not a measured DWE7485 specification.
"""
from pathlib import Path
import argparse
import json
import math
import struct
from collections import Counter

import cadquery as cq

OUT = Path(__file__).resolve().parent


def cylinder(radius, length, x=0):
    return cq.Solid.makeCylinder(radius, length, cq.Vector(x, 0, 0), cq.Vector(1, 0, 0))


def make_elbow(port_od=63.5, clearance=0.6, engagement=32.0, radius=70.0,
               drop=55.0, bore=60.0, wall=3.2):
    socket_id = port_od + clearance
    socket_r = socket_id / 2 + wall
    body_r = bore / 2 + wall
    transition = 8.0
    start = engagement + transition
    assert socket_id >= bore and wall >= 2.4
    assert radius > max(socket_r, body_r) and engagement >= 32
    assert clearance > 0 and drop >= 20 and bore > 0
    socket = cylinder(socket_r, engagement).cut(cylinder(socket_id / 2, engagement))
    taper = cq.Solid.makeCone(socket_r, body_r, transition,
                              cq.Vector(engagement, 0, 0), cq.Vector(1, 0, 0))
    taper = taper.cut(cq.Solid.makeCone(socket_id / 2, bore / 2, transition,
                                      cq.Vector(engagement, 0, 0), cq.Vector(1, 0, 0)))
    path = (cq.Workplane('XZ').moveTo(start, 0)
            .threePointArc((start + radius / math.sqrt(2), -radius + radius / math.sqrt(2)),
                           (start + radius, -radius)).wire())
    bend = (cq.Workplane('YZ', origin=(start, 0, 0))
            .circle(body_r).circle(bore / 2).sweep(path).val())
    end = cq.Vector(start + radius, 0, -radius)
    down = cq.Vector(0, 0, -1)
    outlet = cq.Solid.makeCylinder(body_r, drop, end, down).cut(
        cq.Solid.makeCylinder(bore / 2, drop, end, down))
    shape = socket.fuse(taper, bend, outlet).clean()
    # Three 1.6 mm slots, each with a round termination at x=25 mm.
    # Fully cover these with the saw port before tightening the clamp.
    for angle in (0, 120, 240):
        slot = cq.Solid.makeBox(26, 1.6, wall + 3,
                                cq.Vector(-1, -0.8, socket_id / 2 - 1))
        tip = cq.Solid.makeCylinder(0.8, wall + 3,
                                    cq.Vector(25, 0, socket_id / 2 - 1), cq.Vector(0, 0, 1))
        cutter = slot.fuse(tip).rotate((0, 0, 0), (1, 0, 0), angle)
        shape = shape.cut(cutter)
    # 14 mm wide clamp seat, 0.6 mm deep. Remaining wall is 2.6 mm.
    groove = cylinder(socket_r + 1, 14, 6).cut(cylinder(socket_r - 0.6, 14, 6))
    return shape.cut(groove).clean()


def validate_stl(path):
    data = path.read_bytes()
    n = struct.unpack_from('<I', data, 80)[0]
    assert len(data) == 84 + 50 * n, 'Expected binary STL'
    edges = Counter()
    signed_volume = 0.0
    for i in range(n):
        values = struct.unpack_from('<12fH', data, 84 + 50 * i)
        pts = [tuple(round(c, 5) for c in values[j:j+3]) for j in (3, 6, 9)]
        assert len(set(pts)) == 3, 'Degenerate triangle'
        for a, b in ((0, 1), (1, 2), (2, 0)):
            edges[tuple(sorted((pts[a], pts[b])))] += 1
        a, b, c = [cq.Vector(*p) for p in pts]
        signed_volume += a.dot(b.cross(c)) / 6
    assert all(count == 2 for count in edges.values()), 'Nonmanifold STL'
    assert signed_volume > 0, 'Inverted STL'
    return {'triangles': n, 'closed_manifold': True, 'mesh_volume_mm3': round(signed_volume, 2)}


def export(shape, name):
    assert shape.isValid() and len(shape.Solids()) == 1
    cq.exporters.export(shape, str(OUT / f'{name}.step'))
    cq.exporters.export(shape, str(OUT / f'{name}.stl'), tolerance=0.08, angularTolerance=0.12)
    mesh = validate_stl(OUT / f'{name}.stl')
    assert abs(mesh['mesh_volume_mm3'] / shape.Volume() - 1) < 0.01
    return mesh


def drawing(shape, port_od, clearance):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    import numpy as np
    vertices, faces = shape.tessellate(0.3, 0.15)
    points = np.array([v.toTuple() for v in vertices])
    fig = plt.figure(figsize=(14, 8), facecolor='#f6f7f8')
    ax = fig.add_subplot(121, projection='3d')
    surface = Poly3DCollection(points[np.array(faces)], facecolors='#d5a123',
                               linewidths=0, antialiaseds=False, shade=True,
                               lightsource=matplotlib.colors.LightSource(azdeg=225, altdeg=40))
    surface.set_edgecolor('none')
    ax.add_collection3d(surface)
    ax.set(xlim=(-10, 155), ylim=(-82.5, 82.5), zlim=(-140, 45))
    ax.set_box_aspect((165, 165, 185))
    ax.view_init(elev=22, azim=-150)
    ax.set_axis_off()
    ax.set_title('Printable 90° chip chute', fontsize=17, loc='left', pad=10)
    ax.text2D(0.02, 0.02, 'Three rounded clamp slots • removable slip-on socket', transform=ax.transAxes,
              fontsize=10, color='#354252')
    ax = fig.add_subplot(122)
    t = np.linspace(0, math.pi / 2, 160)
    for rad, color, style in [(33.2, '#243647', '-'), (-33.2, '#243647', '-'),
                              (30, '#8c9bad', '--'), (-30, '#8c9bad', '--')]:
        ax.plot(40+(70+rad)*np.sin(t), -70+(70+rad)*np.cos(t), style, color=color, lw=1.5)
        ax.plot([110+rad, 110+rad], [-70, -125], style, color=color, lw=1.5)
    sr = (port_od + clearance) / 2 + 3.2
    for sign in (-1, 1):
        ax.plot([0, 32, 40], [sign*sr, sign*sr, sign*33.2], color='#243647')
        ax.plot([0, 32, 40], [sign*(sr-3.2), sign*(sr-3.2), sign*30], '--', color='#8c9bad')
    ax.plot([0, 0], [-sr, sr], color='#243647')
    ax.plot([76.8, 143.2], [-125, -125], color='#243647')
    ax.plot([0,40+70*np.sin(math.pi/2)], [0,-70], alpha=0)  # fix shared bounds
    def dim(p, q, label, offset=(0, 0)):
        ax.annotate('', xy=p, xytext=q, arrowprops={'arrowstyle':'<->', 'color':'#2a6792', 'lw':1})
        ax.text((p[0]+q[0])/2+offset[0], (p[1]+q[1])/2+offset[1], label,
                ha='center', va='center', fontsize=10, color='#205675',
                bbox={'facecolor':'#f6f7f8', 'edgecolor':'none', 'pad':2})
    dim((0, 51), (143.2, 51), '143.2 overall', (0, 0))
    dim((164, sr), (164, -125), f'{125+sr:.2f} overall', (0, 0))
    dim((0, -47), (32, -47), '32 grip', (0, -1))
    dim((76.8, -139), (143.2, -139), 'Ø66.4 outlet', (0, -1))
    ax.annotate('R70 centerline', xy=(89.5,-20.5), xytext=(10,-80),
                arrowprops={'arrowstyle':'->','color':'#2a6792'}, fontsize=10, color='#205675')
    ax.text(0, 65, f'Socket ID Ø{port_od+clearance:.1f} • socket OD Ø{2*sr:.1f}\n'
                    'Ø60 flow bore • 3.2 wall • 55 straight drop', fontsize=10, linespacing=1.7)
    ax.set_aspect('equal'); ax.set_xlim(-10,190); ax.set_ylim(-152,85); ax.axis('off')
    ax.set_title('Installed side view · millimeters', fontsize=15, loc='left', pad=10)
    fig.suptitle('DEWALT DWE7485 — bucket elbow prototype', fontsize=21, x=.06, ha='left', y=.96)
    fig.text(.06, .055, f'FIT ASSUMPTION: Ø{port_od:.1f} mm saw port. Print a fit ring before the elbow. '
                       'Physical fit and saw clearance are unverified.', fontsize=10, color='#7c4a19')
    fig.subplots_adjust(top=.86, bottom=.13, left=.04, right=.97, wspace=.06)
    fig.savefig(OUT/'preview.png', dpi=180, facecolor=fig.get_facecolor())
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port-od', type=float, default=63.5)
    parser.add_argument('--clearance', type=float, default=0.6)
    args = parser.parse_args()
    part = make_elbow(args.port_od, args.clearance)
    report = {'assumed_saw_port_od_mm':args.port_od, 'diametral_clearance_mm':args.clearance,
              'cad_volume_cm3':round(part.Volume()/1000, 2), 'parts':{}}
    report['parts']['elbow'] = export(part, 'elbow_installed')
    # Outlet on the build plate; inlet horizontal. Supports are required.
    print_part = part.translate((0, 0, 125))
    report['parts']['elbow_print'] = export(print_part, 'elbow_print')
    bb = print_part.BoundingBox()
    report['print_envelope_mm'] = [round(v, 2) for v in (bb.xlen, bb.ylen, bb.zlen)]
    for delta in (-0.4, 0, 0.4):
        bore = args.port_od + args.clearance + delta
        ring = cq.Workplane('XY').circle(bore/2+3.2).circle(bore/2).extrude(10).val()
        name = f'fit_ring_ID_{bore:.1f}mm'
        report['parts'][name] = export(ring, name)
    drawing(part, args.port_od, args.clearance)
    (OUT/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
