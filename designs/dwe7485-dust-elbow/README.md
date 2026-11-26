# DWE7485 downward bucket elbow — prototype

A removable 90° elbow for directing the rear dust outlet into an independently supported open bucket. This is an original parametric design, not a DEWALT part. It has not been physically fitted or printed. The linked product did not provide accessible dimension data in this session: **63.5 mm saw-port outside diameter is an assumption, not a verified specification.**

## Files

- `elbow_print.stl`: millimeters; outlet mouth on the build plate, downward in the installed orientation. Requires supports.
- `elbow_installed.step`: editable solid in the installed orientation; horizontal saw connection and vertical downward discharge.
- `elbow_installed.stl`: same installed orientation for inspection.
- `fit_ring_ID_63.7mm.stl`, `fit_ring_ID_64.1mm.stl`, `fit_ring_ID_64.5mm.stl`: 10 mm tall full-circumference fit coupons. Filenames are their designed inside diameters. Start with 64.1 mm.
- `build_elbow.py`: adjustable CadQuery source. Change port OD/clearance using command-line arguments; other dimensions are parameters of `make_elbow`.
- `preview.png`: dimensioned preview of the actual CAD surface mesh.
- `validation.json`: geometry and STL validation results; these do not establish physical fit, strength, clearance, or dust performance.

## Default dimensions

| Feature | Dimension |
|---|---:|
| Assumed saw-port outside diameter | 63.5 mm |
| Socket inside diameter | 64.1 mm |
| Diametral clearance | 0.6 mm (0.3 mm per side) |
| Straight socket engagement | 32 mm |
| Socket outside diameter | 70.5 mm |
| Three rounded clamp slots | 1.6 mm wide, ending at 25.8 mm |
| Clamp seat | 14 mm wide, 0.6 mm deep; 6–20 mm from mouth |
| Socket-to-bore taper length | 8 mm |
| Continuous flow bore after taper | 60 mm |
| Bend centerline radius | 70 mm |
| Straight outlet length | 55 mm |
| Body wall thickness | 3.2 mm; 2.6 mm at clamp seat |
| Outlet outside diameter | 66.4 mm |
| Installed envelope | 143.2 × 70.5 × 160.25 mm |
| Horizontal saw-mouth to outlet-axis distance | 110 mm |
| Outlet mouth below saw-port centerline | 125 mm |

The socket fits **over the outside of the saw outlet**. No proprietary bayonet or AirLock latch is modeled. The 60 mm passage may be a restriction if your actual port bore is larger; measure before committing to these defaults.

## Verify the fit first

1. Unplug the saw. Measure the outlet OD in two directions and the unobstructed straight length. Check for ribs, latches, taper, and nearby frame members. This design needs at least 30 mm usable insertion to cover all clamp slots, with 32 mm preferred. If the port cannot cover the slots, revise the socket before use.
2. Print the 64.1 mm ring in your intended material, at 100% scale. It should slide fully onto the intended clamping section without being forced. Use the alternative rings to establish a better fit if needed. A short ring checks diameter only; it cannot verify full-length engagement or interference.
3. Match the elbow socket ID to the best ring by setting `clearance = selected_ring_ID - measured_port_OD`. The supplied elbow uses 64.1 mm ID. Regenerate it if another size fits better; do not scale the whole elbow to adjust the socket.
4. Check the full model against the saw: it reaches 143.2 mm behind the port mouth and 125 mm below the port centerline. Check blade height and bevel travel, the stand, controls, and the bucket rim. No saw or stand interference analysis has been performed.

## Print and install

- PETG is a practical starting material. Use a 0.4 mm nozzle, 0.20 mm layers, 6 perimeters, 5 top/bottom layers and about 25–35% infill. Keep 100% scale and inspect the sliced walls. Settings need tuning for your printer and material.
- `elbow_print.stl` stands on the outlet mouth with the socket horizontal. Use an 8–10 mm brim and removable supports under the bend and inside the horizontal socket as indicated by the slicer. Permit support placement on the part where needed. Preview every layer: bed-only trees may not reach the socket roof. Both ends are open for support removal; confirm your support strategy is removable before printing. This is not a support-free design.
- The solid CAD volume is about 0.13 liters; see `validation.json` for the exact value. Actual material and time depend on slicing, supports and filament.
- Remove all supports, smooth the socket mouth, clear the bore, and inspect layer bonding and slot ends for cracks.
- Slide on by 30–32 mm and aim vertically down. Use a stainless worm-drive clamp with a rated range including approximately 69–71 mm and a band no wider than 12 mm. Tighten gently in the recessed seat; excessive force can crush the plastic or saw outlet. Do not glue to the saw.
- Keep the bucket supported on its own base. Keep the outlet above the rim so the bucket cannot load the elbow or obstruct airflow. Support a long extension independently. If the elbow moves or works loose, stop and revise the fit.

An open bucket collects some chips but is not a dust extractor: airborne fine dust and some chips will escape. Collection efficiency has not been tested. Use appropriate dust extraction and respiratory protection for sawing; keep the bucket from filling up to the outlet.

## Regenerate

From this repository, with CadQuery 2.x and matplotlib installed:

```sh
.venv/bin/python designs/dwe7485-dust-elbow/build_elbow.py --port-od 63.5 --clearance 0.6
```

The command overwrites generated files in this folder. Defaults in the drawing assume the standard 32 mm socket, R70 bend, 60 mm bore, and 55 mm drop; update the drawing annotations if changing those source parameters. Validation checks one valid solid per export, positive mesh volume, every STL edge used exactly twice, and mesh/CAD volume agreement within 1%.
