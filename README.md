# Plate CAM — LinuxCNC plate prototype

A local STEP-to-G-code generator for flat, 1/8-inch plates, with wood and aluminum tool-routing rules and an independent NGC toolpath viewer. STEP/NGC contents are treated as data. No cloud upload or machine connection is used.

## Start on this Mac

Double-click `start.command`, or run:

```sh
cd /Users/rkothakota/Documents/ChatGPT/Random/plate-cam
../.venv/bin/python app.py
```

Open <http://127.0.0.1:8765>. Choose a STEP file, select material and machining settings, then generate. Changing settings invalidates downloads until you regenerate. `output/preview.html` is a saved wood preview; `output/aluminum/preview.html` demonstrates aluminum routing. The supplied TopPlate sample is the earlier CAD with 4.1/14.3 mm holes; updated nominal 4/14 mm holes are supported and covered by geometry tests. Load your revised STEP to machine its latest geometry.

## Hole clearance and operation selection

| Nominal CAD feature | Default target / operation |
|---|---|
| Ø4 mm screw hole | Ø4.24 mm, bore with 4 mm cutter |
| Ø14 mm bearing hole | Ø14.3 mm, 2D contour with 4 mm cutter |
| Other round holes up to and including Ø5 mm | Bore with 4 mm cutter; retain CAD diameter |
| All other openings and outside boundaries | 2D contour |

Clearance targets are editable diameters, not radial allowances: defaults add 0.24 mm to Ø4 and 0.3 mm to Ø14. Legacy nominal Ø4.1 and Ø14.3 inputs use the same 4.24 and 14.3 targets; clearance is not added twice. Only these recognized circular hole families are adjusted. Other features retain their CAD dimensions. A hole that is too small for the selected cutter is rejected explicitly.

## Material and tool rules

| Operation | Wood | Aluminum |
|---|---|---|
| All bores | 4 mm | 4 mm |
| Contours smaller than 18 mm | 4 mm | 4 mm |
| Contours 18 mm and larger | 4 mm | 5 mm |

Classification uses **nominal CAD diameter** for circles and the **smaller XY bounding dimension** for noncircular boundaries. Exactly 18 mm follows the large-contour rule. Narrower necks may make an offset impossible, in which case the planner rejects it. Internal corners are limited by the chosen cutter radius.

WCP-1513 is modeled as a true 4.000 mm cutter (T1/H1 by default); WCP-1514 is a true 5.000 mm cutter (T2/H2). Programs are split by cutter, only when used. Wood therefore normally produces a single 4 mm file containing bores, inner contours, then outer profiles. Aluminum produces a 4 mm file and, where needed, a separate 5 mm file. Within each file, inner cuts precede outer cuts; every part remains screw-held. Export removes an obsolete 5 mm program for the same source stem if the new recipe no longer uses that tool, leaving other jobs untouched.

## Cutting depth and passes

Stock thickness is fixed at 3.175 mm. **Add extra cutting depth into the spoilboard** explicitly enables/disables the allowance. It defaults off, with a saved allowance of 0.20 mm; when disabled, the saved allowance is retained but final depth is exactly Z -3.175 mm. At 0.20 mm enabled, final depth is Z -3.375 mm. The preview and G-code use the same effective depth.

Wood contours enter vertically at the configured entry feed, then cut the entire boundary **once at the final, constant depth**. They do not ramp around the contour or add a second finishing lap. The optional spoilboard allowance is included in that depth. Aluminum contour passes default to **4**, editable from 1 to 50 (for example, choose 3); each aluminum depth pass uses a ramp around the boundary followed by a finishing lap. Circular bores retain the separately configured helix pitch, independent of contour pass count.

Bore feed and contour feeds are independently editable in mm/min. Selecting aluminum defaults the 4 mm contour feed to **300 mm/min** and the 5 mm contour feed to **600 mm/min**. The bore feed remains 1,524 mm/min by default. The page retains separate feed edits for wood and aluminum until reloaded. Feeds and RPM remain trial settings for review with the actual material and machine; helix/ramp feeds are also limited by the vertical entry feed.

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

## Optional aluminum lightening

**Generate lightening openings** defaults off and is available only for aluminum. Choose **Circles**, **Rounded triangles**, or **Rounded hexagons**. Circles use a centered grid, triangles alternate orientation in a triangular lattice, and hexagons use staggered columns. All patterns produce full-thickness openings for each plate. This removes entire slugs, leaving borders and ribs; it does not mill shallow pockets. The original STEP is unchanged.

Adjust opening size (default 25 mm), polygon corner radius (3 mm), rib width between grid openings (10 mm), edge border (10 mm), and clearance from existing holes and cuts (10 mm). These are geometric starting values, **not structurally validated dimensions**. Existing CAD openings and their diameter overrides are both protected, including bearing and screw holes. Candidates crossing a concave boundary, violating clearances, or leaving a disconnected plate are excluded or rejected. Placement uses a regular pattern, not maximum-weight optimization; some available space will remain unused. No structural analysis or knowledge of loads, screw-head diameters, or bearing housing sizes is inferred. Increase protection or disable lightening where load paths require it.

The preview marks full generated openings with yellow outlines and shows their count and estimated percentage reduction in plate weight, based on removed volume relative to the input CAD solid volume. Cutter-center paths retain their tool colors. Generated openings are labeled separately in the operation table and G-code. If no openings fit, the summary reports zero and the original cuts remain available. Changing lightening settings invalidates downloads until regeneration. Disabling the option removes generated openings from the next export; wood never gets generated openings, even if the saved setting is enabled.

Lightening uses 2D contours and the existing aluminum depth passes, extra-depth option and contour feeds. Circles below 18 mm diameter use the 4 mm cutter; 18 mm and larger use 5 mm. Polygon cutter selection uses the smaller **actual rounded XY bound** by the same 18 mm rule. A 25 mm opening with R3 corners currently uses 4 mm for a triangle and 5 mm for a hexagon. Rounded polygon paths use the existing 0.015 mm chord tolerance. Each cutter file runs bores and the screw-installation pause first (if present), then generated openings, existing inner contours, and finally outside cuts. Run 4 mm before 5 mm and secure every part. Through-cut slugs can become loose; arrange retention/removal and review the actual NGC in the viewer before machining.

Opening size means circle diameter, or the diameter through the **sharp polygon vertices before rounding**; it is not across-flats size. Corner radius is disabled for circles. A polygon radius must be at least the selected cutter radius plus 0.05 mm and less than its unrounded inradius minus 0.05 mm. Invalid combinations report an error rather than silently changing the shape. Minimum rib width is also checked geometrically between accepted openings. Removed-volume estimates use the actual rounded geometry.

JSON recipe example: `{"material":"aluminum","lightening_enabled":true,"lightening_pattern":"rounded_hexagon","lightening_diameter":25,"lightening_corner_radius":3,"lightening_rib":10,"lightening_border":10,"lightening_hole_clearance":10}`. Supported pattern values are `circle` (the default for older recipes), `rounded_triangle`, `rounded_hexagon`, and `custom_ribs` (see below). Dimensions are millimeters. Diameter must exceed 5 mm; all spacing values must be positive. To bound generation cost, grids over 1,000 candidate openings per part are rejected. `setup.json` includes per-part counts, removed volume and the overall percentage estimate. Geometry, connectedness, tool routing and G-code regressions are in `test_lightening.py`. Run `node test_lightening_browser.mjs` with the app on port 8765 and headless Chrome on port 9228 (`--disable-extensions`) to check all three patterns, corner-radius validation, the toggle, preview, estimate, wood exclusion and restoration of original paths. To create a standalone sample preview, run:

```sh
../.venv/bin/python app.py examples/TopPlate.step --out output/lightening --settings examples/aluminum-lightening.json
```

The example recipes `examples/aluminum-rounded-triangle.json` and `examples/aluminum-rounded-hexagon.json` select the polygon patterns. Export with either recipe to its own output folder using the same command.

Open `output/lightening/preview.html` for the proposed layout and `output/lightening/viewer.html` for the actual G-code.

## Hole-connected ribs

Choose **Aluminum → Generate lightening openings → Hole-connected ribs**. This mode removes the spaces between retained hole rings, a plate-edge border, and straight ribs you define. It keeps full stock thickness in the ribs; generated openings are through-cuts. Circular, triangular and hexagonal patterns remain available.

1. Load a STEP and generate a preview once. Purple handles mark existing circular hole centers, including large round cutouts.
2. Click two handles on the same plate to connect them. Purple lines and translucent bands mark the material retained as a rib. Click a line or its **Remove** button to delete that connection. **Cancel selection** cancels the first endpoint; **Clear ribs** removes all connections.
3. To connect a hole ring to the outer frame, select its handle and click **Connect to border**. The endpoint is the nearest point on the sampled outside boundary.
4. **Suggest ribs** replaces the current connections with a geometric starting network: a minimum-length spanning tree, up to two nearest-neighbor links per hole, and one link to the border per plate. Review and edit it for your actual load paths. Suggestions do not perform structural optimization.
5. Set rib width, edge border, screw/general-hole protection (**Around holes**), and separate **Bearing protection**. Bearing protection applies to recognized nominal Ø14/14.3 holes. All other existing openings, including noncircular cuts, receive the general protection. Protection is measured outward from the larger of CAD and overridden hole boundaries.
6. Regenerate to calculate the openings and G-code. Yellow boundaries show proposed removal; purple connections show retained material. Download links are removed after edits until regeneration.

Opening size is unused in this mode. **Corner radius** (minimum 2.55 mm) rounds removal regions to support both cutters. **Min opening area** (default 50 mm²) suppresses small cutouts. The planner retains regions surrounding unconnected islands, filters regions that cannot fit one continuous cutter path, checks actual CAD boundaries and clearances, and rejects disconnected final plates. It reports how many regions remained solid. Connect isolated rings to the frame or to a ring already joined to it and regenerate. Noncircular protected islands cannot be selected as endpoints; retain those regions or connect an existing circular-hole rib through them.

The pattern checks geometric clearance and connectedness, **not stiffness, fatigue, buckling or strength**. Ribs may pass across pre-existing openings; those openings remain holes, so inspect the retained framework. Wider bearing supports, fastener-head clearances and additional connections may be needed. Slugs need retention/removal just as in the other through-cut modes.

Use **Download rib recipe JSON** to save your settings and connections, and **Load rib recipe** after selecting the same STEP to restore them. Imported recipes must be regenerated to validate references and create new toolpaths. Connections are also saved in command-line `setup.json` as `rib_connections`, for example `[["P1-H1","P1-H2"],["P1-H1","P1-EDGE"]]`. IDs refer to the original STEP holes in the transformed layout; `P1-EDGE` connects to the nearest edge from the other endpoint. Coordinates follow stock allowances automatically. Loading another STEP in the browser clears connections; recheck IDs before applying a JSON recipe to another model. `lightening_bearing_clearance` defaults to 10 mm; `lightening_min_area` defaults to 50 mm². Wood ignores rib lightening, and disabling lightening restores the original machining paths. Editing remains available while the preview is stale so connections can be drawn in sequence; regenerate before trusting the removal boundaries.

Install updated dependencies with `python -m pip install -r requirements.txt` in your environment; rib geometry uses Shapely 2.1.2 in addition to CadQuery. Run `python -m unittest -v` for geometry and G-code checks. `node test_ribs_browser.mjs` uses the app on port 8765 and headless Chrome with `--disable-extensions --remote-debugging-port=9229` to check drawing, removal, suggestions, border links, persistence, wood exclusion, and actual NGC output. The sample recipe `examples/aluminum-ribs.json` contains a suggested network for the supplied `TopPlate.step` only; it is an editable example, not an approved structural design. Export a standalone preview with `python app.py examples/TopPlate.step --out output/ribs --settings examples/aluminum-ribs.json`.

Limits: 300 connections per recipe, 150 holes for automatic suggestions, and 200 raw candidate regions per plate.

## Stock, zero and workholding

Rotate the entire layout by 90° if X bounds exceed Y, preserving all part placements. The **Extra X / Extra Y** controls independently choose the total stock added to each dimension, in inches. Both default to 0.5 inch (12.7 mm total, 6.35 mm per side), and either may be set to zero. The layout stays centered: half the selected allowance is placed on each side. For example, Extra X = 0.5 inch and Extra Y = 0.25 inch adds 12.7 mm to X and 6.35 mm to Y. Stock dimensions, part coordinates, and emitted paths all use these allowances. Outer cutter paths can extend beyond the stock edges at small allowances; check travel and workholding. JSON recipes use `stock_extra_x` and `stock_extra_y` in **millimeters**, each defaulting to 12.7. Legacy `margin` recipes (millimeters per side) are converted to the new axis allowances; an explicit axis allowance takes precedence. G54 zero is the stock front-left corner at the stock top; +Y points to the rear. Parts must share a top plane and match the 3.175 mm thickness within 0.005 mm.

Secure stock before boring. The optional pause after bores stops the spindle and retracts with M0 so screws can be installed through selected completed holes. Retain each finished part and keep screw heads clear of cutting paths and travel. Contours leave inner slugs; arrange their retention/removal. Fixture, screw-head, holder and travel-limit collision checks are not modeled.

Programs use the sample's G53 Z0 retract and G43 Hn tool-table length offsets. Verify the machine retract position and set each tool length before running its file. Preserve the G54 XY origin and stock-top Z zero across cutter changes. Review paths in the NGC viewer and LinuxCNC backplot before physical cutting.

## View actual NGC toolpaths

Open <http://127.0.0.1:8765/viewer>, select **NGC toolpath viewer** in the app header, or use **View 4 mm paths / View 5 mm paths** beside each download. The viewer reads the actual emitted G-code, independently of the STEP machining-plan preview. A newly generated recipe is passed to the viewer, including any changed depth or feeds.

For an offline version, open `output/viewer.html` in a browser. It includes both generated TopPlate programs, and **Open .ngc** can load your original Fusion file or another supported numeric milling program directly from disk. This standalone file needs no Python, LinuxCNC, internet connection, or running local server. Regenerate it with the command-line export to update its embedded programs. NGC files are treated as data and are never executed or sent to a CNC.

- **Top XY / 3D orbit** switch views. Drag to rotate, Shift-drag to pan, and scroll to zoom. **Fit view** resets zoom/pan.
- Rapid moves are amber, feed/cutting moves green, and helices or descending ramps blue. The checkboxes control visibility.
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

Flat, constant-section solids already parallel to XY with straight/circular edges and through cuts. Multiple parts retain their relative placement; no nesting or rearrangement is performed. Parts require separation greater than the larger selected outer cutter diameter plus 0.01 mm. Noncircular openings must admit one continuous inward cutter offset.

Blind pockets, countersinks, side holes, chamfers, spline edges, wrong thickness, and holes too small for the cutter are rejected. Circular paths use analytic G3 arcs; noncircular curved boundaries are discretized at 0.015 mm deflection. No facing, pocket clearing, tabs or probing is implemented.

## Command-line export and tests

```sh
../.venv/bin/python app.py examples/TopPlate.step --out output
../.venv/bin/python app.py examples/TopPlate.step --out output/aluminum --settings examples/aluminum.json
../.venv/bin/python -m unittest -v
node --test test_ngc.cjs
```

Export writes one program per used cutter, `setup.json`, and standalone `preview.html` and `viewer.html`. Override settings with a JSON object and `--settings`. For example, `{"material":"aluminum","aluminum_passes":3,"extra_depth_enabled":false}` uses three contour depth passes and no spoilboard allowance. Feed recipe keys are `bore_feed4`, `contour_feed4`, and `contour_feed5`, all in mm/min. Defaults depend on material unless explicitly overridden. Legacy `feed4` recipes set both 4 mm feeds and `feed5` sets the 5 mm contour feed; explicit new keys take precedence. Regeneration replaces outputs for that job.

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
