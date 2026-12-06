# Plate CAM — LinuxCNC plate prototype

A local STEP-to-G-code generator for flat, single-thickness plates, with wood, polycarbonate, and aluminum tool-routing rules and an independent NGC toolpath viewer. STEP/NGC contents are treated as data. No cloud upload or machine connection is used.

## Start on this Mac

Double-click `start.command`, or run:

```sh
cd /Users/rkothakota/Documents/ChatGPT/CNC
../.venv/bin/python app.py
```

Open <http://127.0.0.1:8765>. The three-panel UI keeps machining inputs on the left, the plate preview in the center, and stock/job settings on the right. Choosing a STEP immediately loads a geometry-only preview; select material and cutter settings, then generate reviewed toolpaths and G-code. Changing settings invalidates downloads until you regenerate. `output/preview.html` is a saved wood preview; `output/aluminum/preview.html` demonstrates aluminum routing. The supplied TopPlate sample is the earlier CAD with 4.1/14.3 mm holes; updated nominal 4/14 mm holes are supported and covered by geometry tests.

## Hole clearance and operation selection

| Nominal CAD feature | Default target / operation |
|---|---|
| Ø4 mm screw hole | Ø4.24 mm, bore with 4 mm cutter |
| Ø14 mm bearing hole | Ø14.3 mm, 2D contour with 5 mm cutter in aluminum |
| Other round holes up to and including Ø5 mm | Bore with 4 mm cutter; retain CAD diameter |
| All other openings and outside boundaries | 2D contour |

Clearance targets are editable diameters, not radial allowances: defaults add 0.24 mm to Ø4 and 0.3 mm to Ø14. Legacy nominal Ø4.1 and Ø14.3 inputs use the same 4.24 and 14.3 targets; clearance is not added twice. Only these recognized circular hole families are adjusted. Other features retain their CAD dimensions. A hole that is too small for the selected cutter is rejected explicitly.

For an aluminum noncircular internal contour, PlateCAM first tries the 5 mm cutter when its overall size allows it. If the actual shape has narrow strokes or necks that prevent a valid 5 mm offset, it automatically falls back to the 4 mm cutter. Only when the 4 mm cutter also cannot fit does PlateCAM minimally enlarge the opening outward in 0.05 mm increments. Low-compactness shapes such as lettering must have at least 95% of their original boundary reached by the cutter sweep, preventing a surviving offset fragment from dropping an `R`, `A`, or `N` branch. The generated preview marks every adjusted boundary in orange and reports the enlargement per side. Generation still fails if the adjustment would cross the outer boundary, collide with another opening, or require more than one 4 mm cutter radius of enlargement.

## Material and tool rules

| Operation | Wood | Polycarbonate | Aluminum |
|---|---|---|---|
| All bores | 4 mm | 4 mm | 4 mm |
| Contours up to 5.02 mm | 4 mm | 4 mm | 4 mm |
| Contours larger than 5.02 mm | 4 mm | 4 mm | 5 mm |

Classification uses **nominal CAD diameter** for circles and the **smaller XY bounding dimension** for noncircular boundaries. Aluminum uses the largest cutter with at least 0.02 mm diametral path clearance, so recognized bearing holes use 5 mm while true bores up to 5 mm remain on 4 mm. A noncircular opening that passes this overall-size check but has narrower local geometry falls back from 5 mm to 4 mm before any automatic enlargement is considered. Internal corners are limited by the chosen cutter radius.

WCP-1513 is modeled as a true 4.000 mm cutter (T1/H1 by default); WCP-1514 is a true 5.000 mm cutter (T2/H2). Programs are split by cutter, only when used. Wood and polycarbonate produce a single 4 mm file containing bores, inner contours, then outer profiles. Aluminum produces a 4 mm file and, where needed, a separate 5 mm file. Within each file, inner cuts precede outer cuts; every part remains screw-held. Export removes an obsolete 5 mm program for the same source stem if the new recipe no longer uses that tool, leaving other jobs untouched.

Wood and polycarbonate lock contour selection to **4 mm only**. Aluminum defaults to **4 mm + 5 mm**, but the UI can force every bearing, inner, and outer contour onto the 4 mm cutter. The 5 mm pass control and 5 mm feed/spindle fields are disabled whenever that cutter is not selected.

## Cutting depth and passes

PlateCAM automatically detects the shared plate thickness from the STEP solids, including metric sizes such as **1.5 mm** and inch sizes such as 1/8 and 1/4 inch. Every part must have the same thickness within 0.005 mm and use the same axis; mixed-thickness files are rejected. **Add extra cutting depth into the spoilboard** explicitly enables/disables the allowance. It defaults off, with a saved allowance of 0.20 mm. The preview and G-code use the detected stock thickness plus that allowance when enabled.

Wood and polycarbonate contours enter vertically at the configured entry feed, then cut the entire boundary **once at the final, constant depth** with the 4 mm cutter. The optional spoilboard allowance is included in that depth. Aluminum contour passes are calculated from detected thickness using maximum nominal step-downs of **1.1 mm for the 4 mm cutter** and **1.6 mm for the 5 mm cutter**. Thus 1.5 mm aluminum uses 2 passes with 4 mm and 1 pass with 5 mm; 3.175 mm aluminum uses 3 and 2 passes. After generation, either displayed pass count can be edited and regenerated; clearing a pass field restores automatic calculation. Explicit command-line/JSON overrides remain supported. Every pass steps down vertically and cuts the boundary exactly once; no finishing laps are generated. Circular bores retain the separately configured helix pitch.

Bore feed and contour feeds are independently editable in mm/min. Selecting aluminum defaults the 4 mm contour feed to **300 mm/min** and the 5 mm contour feed to **600 mm/min**. Polycarbonate initially uses the existing wood feed values. The bore feed remains 1,524 mm/min by default. The page retains separate feed edits for each material until reloaded. Feeds and RPM remain trial settings for review with the actual material and machine; helix feed is limited by the vertical entry feed, which also controls contour step-downs.

| Setting | Initial value |
|---|---:|
| 4 mm / 5 mm spindle | 22,000 RPM each |
| 4 mm bore feed (both materials) | 1,524 mm/min |
| 4 mm contour feed: wood / aluminum | 1,524 / 300 mm/min |
| 5 mm contour feed: wood (unused) / aluminum | 1,000 / 600 mm/min |
| Vertical entry feed | 300 mm/min |
| Small-bore helix pitch | 0.143 mm/revolution |
| Clearance above stock / approach height | 15 mm / 1 mm |

The 4 mm spindle speed for screw holes was user-confirmed. The bore feed and wood 4 mm contour feed came from the Fusion sample. Aluminum contour defaults are the requested 300/600 mm/min. Other feeds and entries remain trial settings. The sample's F22000 vertical entry is not reused.

## Optional automatic rib lightening

**Generate balanced mixed-cell web** defaults off and is available only for aluminum. Recognized 14/14.3 mm bearing holes receive a 4 mm finished protected ring and exactly five designated star spokes wherever geometry permits. After the first preview, click highlighted 4/4.1 mm holes to mark only wheel/load attachments as structural; selected holes receive the same five-spoke 4 mm boss. Ordinary interior holes are preserved on one 6 mm carrier rib and border holes remain in the frame. Star rotation is adjustable from 0° through less than 72°. Pocket contours are offset for the selected 4 or 5 mm cutter, so the protection value measures finished material from the hole boundary to the milled pocket boundary—not to the tool centerline.

The optimizer targets 60% plate-mass removal by default and reports the achieved percentage and shortfall instead of weakening required geometry to force the target. It starts from a deterministic web, preserves bearing spokes and ordinary-hole carrier ribs, and removes other internal edges to form larger mixed-shape openings. Default broad/near-bearing spans are 80/60 mm, the edge frame is 6 mm, and retained ribs are 6 mm. Every protected boss cluster also requires two edge-disjoint paths to the frame. Cells are rounded, cutter-eroded, sweep-checked and validated against the exact STEP solid.

This is **geometric automation, not structural analysis**. It does not calculate stiffness, fatigue, buckling, fastener loads, or required bearing support. Review every proposed rib, increase widths or clearances where needed, and inspect the actual NGC before machining. Through-cuts create loose slugs that must be retained or removed safely.

After generation, click two purple junction handles to add a retained edge or click an edge to remove it. Any edit switches the recipe to manual mode. Manual layouts must still pass span, clearance, and connected-solid checks before export. **Regenerate automatic web** discards manual edges and rebuilds the deterministic mesh.

Key settings are removal target, bearing connection count, rib width, broad-area and near-bearing span limits, mesh-angle target, edge border, selected-hole/bearing protection, corner radius and minimum area. Version 4 recipes persist `strong_hole_ids`; manual recipes also store explicit `web_edges`. Automatic recipes store parameters and regenerate the optimized web. Legacy pattern recipes migrate to automatic mode, while saved `custom_ribs` connections remain manual constraints.

Generated openings use the normal aluminum contour passes, feeds, cutter-selection rule and optional extra depth. `setup.json` records initial/final/pruned edge counts, cell-family distribution, adaptive spans, redundancy, design hash, removed volume and estimated mass reduction.

An experimental single-feature Onshape port is available in
[`onshape/`](onshape/README.md). It generates guide curves, accepts selected
load-bearing hole faces and upstream sketch edges for extra ribs, and can
subtract the resulting pockets directly in a Part Studio. FeatureScript creates
model geometry only; Onshape CAM remains responsible for toolpaths and G-code.

Install dependencies with `python -m pip install -r requirements.txt`, then run `python -m unittest -v`. Browser regressions are `test_lightening_browser.mjs` and `test_ribs_browser.mjs`. Export the supplied automatic example with:

```sh
python app.py examples/TopPlate.step --out output/ribs --settings examples/aluminum-ribs.json
```

Limits: 2,000 saved web edges and 600 raw candidate regions per plate.

## Stock, zero and workholding

PlateCAM detects the shared plate-thickness axis and automatically rotates it to Z. The default **Long side → Y** orientation puts the longer stock dimension on Y; **Long side → X** rotates the complete layout by 90° instead, preserving all relative part placements. JSON recipes use `stock_orientation` values `long_y` or `long_x`. The **Extra X / Extra Y** controls independently choose the total stock added to each dimension, in inches. Both default to 0.5 inch (12.7 mm total, 6.35 mm per side), and either may be set to zero. The layout stays centered: half the selected allowance is placed on each side. For example, Extra X = 0.5 inch and Extra Y = 0.25 inch adds 12.7 mm to X and 6.35 mm to Y. Stock dimensions, part coordinates, and emitted paths all use these allowances. Outer cutter paths can extend beyond the stock edges at small allowances; check travel and workholding. JSON recipes use `stock_extra_x` and `stock_extra_y` in **millimeters**, each defaulting to 12.7. Legacy `margin` recipes (millimeters per side) are converted to the new axis allowances; an explicit axis allowance takes precedence. G54 zero is the stock front-left corner at the stock top; +Y points to the rear. Parts must share one thickness axis and thickness within 0.005 mm.

Secure stock before boring. The optional pause after bores stops the spindle and retracts with M0 so screws can be installed through selected completed holes. Retain each finished part and keep screw heads clear of cutting paths and travel. Contours leave inner slugs; arrange their retention/removal. Fixture, screw-head, holder and travel-limit collision checks are not modeled.

Programs use the sample's G53 Z0 retract and G43 Hn tool-table length offsets. Verify the machine retract position and set each tool length before running its file. Preserve the G54 XY origin and stock-top Z zero across cutter changes. Review paths in the NGC viewer and LinuxCNC backplot before physical cutting.

## View actual NGC toolpaths

Open <http://127.0.0.1:8765/viewer>, select **NGC toolpath viewer** in the app header, or use **View 4 mm paths / View 5 mm paths** beside each download. The viewer reads the actual emitted G-code, independently of the STEP machining-plan preview. A newly generated recipe is passed to the viewer, including any changed depth or feeds.

For an offline version, open `output/viewer.html` in a browser. It includes both generated TopPlate programs, and **Open .ngc** can load your original Fusion file or another supported numeric milling program directly from disk. This standalone file needs no Python, LinuxCNC, internet connection, or running local server. Regenerate it with the command-line export to update its embedded programs. NGC files are treated as data and are never executed or sent to a CNC.

- **Top XY / 3D orbit** switch views. Drag to rotate, Shift-drag to pan, and scroll to zoom. **Fit view** resets zoom/pan.
- Rapid moves are amber, feed/cutting moves green, helices or descending ramps blue, and automatically enlarged opening paths orange. The checkboxes control visibility.
- **Play tool movement** above the view starts animation; the lower Play button does the same. A large labeled crosshair marks the tool tip. Bright colored paths show completed movement; faint paths show the rest of the program. **Step** and the slider advance the marker and matching source highlight.
- **Go to line** positions the marker at a requested file line (for example, `200`) or a numbered G-code block (for example, `N400` in a Fusion program). It brings an off-screen target back into view. Clicking a source line also jumps to it. Editing the target pauses playback and preserves the typed value until you submit it. Invalid targets show an explanation. M0/M1 stop playback; Play resumes it. Optional M1 is always shown as a stop in this viewer.
- **Z scale** defaults to actual dimensions; 5× and 10× exaggeration help inspect shallow cuts. **Tool Ø** affects only the displayed tip ring. NGC usually does not contain the tool's physical diameter.
- Playback speed is blocks per second, not actual cutting time. The view shows commanded cutter-center motion, not a stock-removal simulation or collision check.

The reader supports numeric G0/G1/G2/G3, center/radius arcs, full-circle and multi-turn helices, G17/G18/G19 planes, G20/G21 units, G90/G91 endpoints, and G90.1/G91.1 centers. All displayed coordinates are converted to millimeters. It explicitly rejects unsupported features such as canned cycles, expressions, subprograms, cutter compensation, and changes between work coordinate systems after movement begins. G53 machine moves are listed but not plotted without machine/work offsets. Unknown starting positions and tool-change motion are omitted and explained in the notes; the viewer never invents a machine-to-work transform. Work coordinates and arc radii are limited to a generous ±1,000,000 mm display range.

The original Fusion example and both generated programs were checked. Parser tests also cover all three arc planes, units, arc formats, unsupported operations and source-line mapping:

```sh
node --test test_ngc.cjs
```

Node is only required for developer tests, not for using the viewer. The UI regression test `node test_viewer_browser.mjs` uses Chrome launched with `--headless --remote-debugging-port=9226` (Node 22+). It checks preserved line input, file-line and N-block jumps, visible playback, tool centering, and pause/resume behavior.

## Supported geometry

Flat, constant-section solids with straight, circular, or B-spline edges and through cuts. The shared thickness axis may be X, Y, or Z and is automatically oriented to Z. Multiple parts retain their relative placement; no nesting or rearrangement is performed. Parts require separation greater than the larger selected outer cutter diameter plus 0.01 mm. Noncircular openings must admit one continuous inward cutter offset.

Blind pockets, countersinks, side holes, chamfers, unsupported curve types, wrong thickness, and holes too small for the cutter are rejected. Circular paths use analytic G3 arcs; B-spline and other supported noncircular boundaries are discretized at 0.015 mm deflection. No facing, pocket clearing, tabs or probing is implemented.

## Command-line export and tests

```sh
../.venv/bin/python app.py examples/TopPlate.step --out output
../.venv/bin/python app.py examples/TopPlate.step --out output/aluminum --settings examples/aluminum.json
../.venv/bin/python -m unittest -v
node --test test_ngc.cjs
```

Export writes one program per used cutter, `setup.json`, and standalone `preview.html` and `viewer.html`. Override settings with a JSON object and `--settings`. For example, `{"material":"aluminum","aluminum_passes4":3,"aluminum_passes5":2,"extra_depth_enabled":false}` uses three 4 mm contour passes, two 5 mm contour passes, and no spoilboard allowance. Feed recipe keys are `bore_feed4`, `contour_feed4`, and `contour_feed5`, all in mm/min. Defaults depend on material unless explicitly overridden. Legacy `aluminum_passes` recipes apply that count to both cutters; legacy `feed4` recipes set both 4 mm feeds and `feed5` sets the 5 mm contour feed. Explicit new keys take precedence. Regeneration replaces outputs for that job.

## Fresh checkout setup

Use Python 3.12. From the repository directory, create a local environment:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

The Mac launcher prefers this directory's `.venv`, and falls back to the existing workspace environment at `../.venv` on the original development machine.

Generated programs, previews, test reports, and virtual environments are excluded from Git. The STEP example and aluminum recipe are included. Generate the test fixtures before running the tests on a fresh checkout:

```sh
.venv/bin/python app.py examples/TopPlate.step --out output
.venv/bin/python app.py examples/TopPlate.step --out output/aluminum --settings examples/aluminum.json
.venv/bin/python -m unittest -v
node --test test_ngc.cjs
```

The generated standalone `output/viewer.html` needs only a browser. Node is only required for developer tests. The optional stock-controls regression test is `node test_stock_browser.mjs`; start the app on port 8765 and Chrome with `--headless --disable-extensions --remote-debugging-port=9227` first (Node 22+). It checks default and independent allowances, zero stock, invalid entries, unit conversion, emitted toolpath positions, bearing targets, material feed defaults, and independent feed edits.

## Publish to GitHub later

After creating an empty GitHub repository, substitute its URL below:

```sh
git remote add origin https://github.com/YOUR_USERNAME/plate-cam.git
git push -u origin main
```

Until a remote is added and pushed, this repository stays local.

## References

- WCP-1513: <https://wcproducts.com/products/wcp-1513>
- WCP-1514: <https://wcproducts.com/products/wcp-1514>
- LinuxCNC: <https://linuxcnc.org/docs/html/gcode/g-code.html>
