# Automatic Rib Lightening for Onshape

`automatic_rib_lightening.fs` is a single Onshape custom feature. It combines:

- automatic nominal 14 mm bearing recognition;
- user selection of load-bearing cylindrical hole faces;
- five-spoke protected-hole stars;
- one carrier rib through ordinary nominal 4 mm holes;
- a broad triangular retained web;
- optional upstream sketch edges as extra ribs;
- visible generated guide curves;
- a preview-only mode; and
- automatic through-pocket subtraction.

The feature is geometric automation, not structural analysis. Review the result
and perform appropriate engineering validation before manufacturing.

## Install

1. In the target Onshape document, create a **Feature Studio**.
2. Copy all of `automatic_rib_lightening.fs` into the Feature Studio.
3. Use the current FeatureScript version, but import `geometry.fs` rather than
   the default `common.fs`. For the reported current version, the first lines
   are:

   ```featurescript
   FeatureScript 3132;
   import(path : "onshape/std/geometry.fs", version : "3132.0");
   ```
4. Commit the Feature Studio.
5. Add **Automatic Rib Lightening** to the Part Studio toolbar.

The checked-in source currently uses FeatureScript 3132.

## Use

1. Select one constant-thickness plate body and its planar top face.
2. Select cylindrical 4 mm wheel/load attachment faces under
   **Load-bearing hole faces**.
3. Optionally select edges from an upstream normal sketch under
   **Extra rib sketch edges**. These become additional 6 mm retained ribs.
4. Enable **Preview guides only** to inspect the automatic web, bearing stars,
   ordinary-hole carriers, and extra ribs without changing the plate.
5. Disable **Preview guides only** to create the pockets.
6. Leave **Keep guide curves** enabled if the layout should remain visible.

Changing selected load-bearing holes or extra-rib sketch edges regenerates the
same custom feature; no second custom feature is required.

## Defaults

- Rib width: 6 mm
- Edge border: 6 mm
- Protected ring measured from finished hole boundary: 4 mm
- Broad web span: 80 mm
- Bearing detection: 14 mm diameter with 0.3 mm tolerance
- Protected-hole star: five spokes, 30° rotation

The pocket geometry is the finished part shape. A downstream CAM operation
should use a 5 mm endmill and must preserve the modeled boundaries.

## Onshape validation checklist

FeatureScript cannot be compiled or regenerated outside Onshape. Before using
the feature on production geometry:

1. Confirm the Feature Studio compiles against the document's current standard
   library version.
2. Test a simple rectangular 3.175 mm plate containing one 14 mm hole and
   several 4 mm holes.
3. Verify each detected/selected protected hole has a 4 mm finished ring and
   five spokes.
4. Verify an unselected 4 mm hole receives only one carrier rib.
5. Add an upstream sketch line, select it as an extra rib, and confirm it is
   retained after pocket subtraction.
6. Check that the 6 mm border remains around the complete perimeter.
7. Inspect concave outlines and circular outer edges carefully. The feature
   retains the border with solids swept along the convex outer top perimeter;
   this avoids failures caused by globally offsetting narrow or concave plate
   outlines.
8. Confirm the final body remains one valid solid and inspect every pocket in
   Onshape CAM before generating machine code.

## Current scope

- Flat, constant-thickness plates are required.
- Hole axes must be normal to the selected top face.
- Automatic bearing recognition is diameter-based. The user selection is the
  authority for load-bearing 4 mm holes.
- The calculated guide geometry is feature-owned. User modifications are made
  through hole selections and upstream extra-rib sketch edges.
- The triangular broad web is intentionally simpler than the desktop
  optimizer's Delaunay/mixed-cell implementation because FeatureScript does not
  provide equivalent polygon optimization primitives.
- FeatureScript creates model geometry only; Onshape CAM creates toolpaths and
  G-code.
