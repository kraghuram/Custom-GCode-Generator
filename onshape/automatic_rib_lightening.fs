FeatureScript 3132;
import(path : "onshape/std/geometry.fs", version : "3132.0");

/**
 * Automatic Rib Lightening -- Version 1.3
 *
 * One custom feature which:
 *  - detects nominal 14 mm bearing holes;
 *  - lets the user select load-bearing hole faces;
 *  - accepts optional sketch edges as extra ribs;
 *  - produces visible calculated guide curves;
 *  - optionally removes the pocket volume from a constant-thickness plate.
 *
 * The generated layout is geometric automation, not structural analysis.
 */

export const RIB_WIDTH_BOUNDS =
{
    (meter) : [0.0001, 0.006, 0.1],
    (centimeter) : 0.6,
    (millimeter) : 6,
    (inch) : 0.236
} as LengthBoundSpec;

export const BORDER_WIDTH_BOUNDS =
{
    (meter) : [0.0001, 0.006, 0.1],
    (centimeter) : 0.6,
    (millimeter) : 6,
    (inch) : 0.236
} as LengthBoundSpec;

export const RING_WIDTH_BOUNDS =
{
    (meter) : [0.0001, 0.004, 0.1],
    (centimeter) : 0.4,
    (millimeter) : 4,
    (inch) : 0.157
} as LengthBoundSpec;

export const SPAN_BOUNDS =
{
    (meter) : [0.01, 0.08, 1],
    (centimeter) : 8,
    (millimeter) : 80,
    (inch) : 3.15
} as LengthBoundSpec;

export const DIAMETER_TOLERANCE_BOUNDS =
{
    (meter) : [0.00001, 0.0003, 0.005],
    (centimeter) : 0.03,
    (millimeter) : 0.3,
    (inch) : 0.012
} as LengthBoundSpec;

export const STAR_ROTATION_BOUNDS =
{
    (radian) : [0, PI / 6, 2 * PI / 5 - 0.000001],
    (degree) : 30
} as AngleBoundSpec;

function addLine(sketch is Sketch, name is string, a is Vector, b is Vector)
{
    skLineSegment(sketch, name, {
                "start" : a,
                "end" : b
            });
}

function axisPlaneIntersection(cylinder is Cylinder, sketchPlane is Plane) returns Vector
{
    const axisDirection = cylinder.coordSystem.zAxis;
    const denominator = dot(axisDirection, sketchPlane.normal);
    if (abs(denominator) < 0.999)
        throw regenError("Hole axes must be normal to the selected top face.");
    const distanceAlongAxis =
            dot(sketchPlane.origin - cylinder.coordSystem.origin, sketchPlane.normal) /
            denominator;
    return cylinder.coordSystem.origin + axisDirection * distanceAlongAxis;
}

function queryContains(context is Context, container is Query, entity is Query) returns boolean
{
    return !isQueryEmpty(context, qIntersection([container, entity]));
}

function outerPerimeterEdges(context is Context, body is Query, topPlane is Plane) returns Query
{
    var result = [];
    const edges = evaluateQuery(context, qOwnedByBody(body, EntityType.EDGE));
    for (var edge in edges)
    {
        const firstPoint = evEdgeTangentLine(context, {
                    "edge" : edge,
                    "parameter" : 0.25
                }).origin;
        const secondPoint = evEdgeTangentLine(context, {
                    "edge" : edge,
                    "parameter" : 0.75
                }).origin;
        if (abs(dot(firstPoint - topPlane.origin, topPlane.normal)) > 0.001 * millimeter ||
            abs(dot(secondPoint - topPlane.origin, topPlane.normal)) > 0.001 * millimeter)
            continue;
        if (evEdgeConvexity(context, { "edge" : edge }) != EdgeConvexityType.CONVEX)
            continue;

        result = append(result, edge);
    }
    return qUnion(result);
}

function addTriangularWeb(sketch is Sketch, bounds is Box3d, pitch is ValueWithUnits)
{
    const minX = bounds.minCorner[0] - pitch;
    const maxX = bounds.maxCorner[0] + pitch;
    const minY = bounds.minCorner[1] - pitch;
    const maxY = bounds.maxCorner[1] + pitch;
    const height = maxY - minY;
    var index = 0;

    var y = minY;
    while (y <= maxY)
    {
        addLine(sketch, "horizontal" ~ index,
                vector(minX, y), vector(maxX, y));
        index += 1;
        y += pitch;
    }

    var x = minX - height;
    while (x <= maxX + height)
    {
        addLine(sketch, "diagonalA" ~ index,
                vector(x, minY), vector(x + height, maxY));
        index += 1;
        x += pitch;
    }

    x = minX;
    while (x <= maxX + 2 * height)
    {
        addLine(sketch, "diagonalB" ~ index,
                vector(x, minY), vector(x - height, maxY));
        index += 1;
        x += pitch;
    }
}

function makeRibSolids(context is Context, baseId is Id, edges is Query,
        direction is Vector, depth is ValueWithUnits, width is ValueWithUnits) returns map
{
    var bodies = [];
    var failed = 0;
    var index = 0;
    for (var edge in evaluateQuery(context, edges))
    {
        const sheetId = baseId + ("sheet" ~ index);
        const solidId = baseId + ("solid" ~ index);
        try
        {
            opExtrude(context, sheetId, {
                        "entities" : edge,
                        "direction" : direction,
                        "endBound" : BoundingType.BLIND,
                        "endDepth" : depth
                    });
            opThicken(context, solidId, {
                        "entities" : qCreatedBy(sheetId, EntityType.BODY),
                        "thickness1" : width / 2,
                        "thickness2" : width / 2,
                        "keepTools" : false
                    });
            bodies = append(bodies, qCreatedBy(solidId, EntityType.BODY));
        }
        catch
        {
            failed += 1;
        }
        index += 1;
    }
    return { "bodies" : bodies, "failed" : failed };
}

function subtractRetainedSolids(context is Context, baseId is Id,
        target is Query, tools is array) returns map
{
    var currentTarget = target;
    var failed = 0;
    var index = 0;
    for (var tool in tools)
    {
        var interferes = false;
        for (var collision in evCollision(context, {
                    "tools" : tool,
                    "targets" : currentTarget
                }))
        {
            if (collision["type"] == ClashType.INTERFERE)
                interferes = true;
        }
        if (!interferes)
        {
            opDeleteBodies(context, baseId + ("unused" ~ index), {
                        "entities" : tool
                    });
            index += 1;
            continue;
        }

        const trackedTarget = startTracking(context, currentTarget);
        try
        {
            opBoolean(context, baseId + ("tool" ~ index), {
                        "targets" : currentTarget,
                        "tools" : tool,
                        "operationType" : BooleanOperationType.SUBTRACTION
                    });
            currentTarget = qUnion([currentTarget, trackedTarget]);
        }
        catch
        {
            failed += 1;
        }
        index += 1;
    }
    return { "target" : currentTarget, "failed" : failed };
}

annotation { "Feature Type Name" : "Automatic Rib Lightening",
             "Feature Type Description" :
                     "Generate protected hole stars, editable extra ribs, guides, and through-pocket geometry." }
export const automaticRibLightening = defineFeature(function(context is Context, id is Id, definition is map)
    precondition
    {
        annotation { "Name" : "Plate body",
                     "Filter" : EntityType.BODY && BodyType.SOLID,
                     "MaxNumberOfPicks" : 1 }
        definition.plate is Query;

        annotation { "Name" : "Top face",
                     "Filter" : EntityType.FACE && GeometryType.PLANE,
                     "MaxNumberOfPicks" : 1 }
        definition.topFace is Query;

        annotation { "Name" : "Load-bearing hole faces",
                     "Description" : "Select cylindrical 4 mm wheel/load attachment faces.",
                     "Filter" : EntityType.FACE && GeometryType.CYLINDER }
        definition.loadBearingHoles is Query;

        annotation { "Name" : "Extra rib sketch edges",
                     "Description" : "Optional upstream sketch edges which become additional retained ribs.",
                     "Filter" : EntityType.EDGE }
        definition.extraRibs is Query;

        annotation { "Name" : "Automatically detect 14 mm bearings", "Default" : true }
        definition.autoDetectBearings is boolean;

        annotation { "Name" : "Rib width" }
        isLength(definition.ribWidth, RIB_WIDTH_BOUNDS);

        annotation { "Name" : "Edge border" }
        isLength(definition.borderWidth, BORDER_WIDTH_BOUNDS);

        annotation { "Name" : "Protected ring width" }
        isLength(definition.ringWidth, RING_WIDTH_BOUNDS);

        annotation { "Name" : "Broad web span" }
        isLength(definition.webSpan, SPAN_BOUNDS);

        annotation { "Name" : "Bearing diameter tolerance" }
        isLength(definition.diameterTolerance, DIAMETER_TOLERANCE_BOUNDS);

        annotation { "Name" : "Star rotation" }
        isAngle(definition.starRotation, STAR_ROTATION_BOUNDS);

        annotation { "Name" : "Preview guides only", "Default" : false }
        definition.previewOnly is boolean;

        annotation { "Name" : "Keep guide curves", "Default" : true }
        definition.keepGuides is boolean;
    }
    {
        if (size(evaluateQuery(context, definition.plate)) != 1)
            throw regenError("Select one solid plate body.", ["plate"]);
        if (size(evaluateQuery(context, definition.topFace)) != 1)
            throw regenError("Select one planar top face.", ["topFace"]);
        if (isQueryEmpty(context, qIntersection([
                        qOwnerBody(definition.topFace), definition.plate
                    ])))
            throw regenError("The selected top face must belong to the selected plate.", ["topFace"]);

        const topPlane = evPlane(context, { "face" : definition.topFace });
        const plateCSys = coordSystem(topPlane.origin, topPlane.x, topPlane.normal);
        const bounds = evBox3d(context, {
                    "topology" : definition.plate,
                    "cSys" : plateCSys,
                    "tight" : true
                });
        const negativeDepth = abs(bounds.minCorner[2]);
        const positiveDepth = abs(bounds.maxCorner[2]);
        const inward = negativeDepth >= positiveDepth ? -topPlane.normal : topPlane.normal;
        const thickness = max(negativeDepth, positiveDepth);
        if (thickness <= 0 * millimeter)
            throw regenError("The selected plate must have nonzero thickness.", ["plate"]);

        const ribSketchId = id + "ribGuides";
        var ribSketch = newSketchOnPlane(context, ribSketchId, {
                    "sketchPlane" : topPlane
                });
        addTriangularWeb(ribSketch, bounds, definition.webSpan);

        const ringSketchId = id + "ringGuides";
        var ringSketch = newSketchOnPlane(context, ringSketchId, {
                    "sketchPlane" : topPlane
                });

        var protectedHoles = [];
        const cylindricalFaces = evaluateQuery(context,
                qGeometry(qOwnedByBody(definition.plate, EntityType.FACE),
                        GeometryType.CYLINDER));
        var guideIndex = 0;
        for (var holeFace in cylindricalFaces)
        {
            const cylinder = evSurfaceDefinition(context, { "face" : holeFace });
            if (!(cylinder is Cylinder) ||
                abs(dot(cylinder.coordSystem.zAxis, topPlane.normal)) < 0.999)
                continue;

            const center3d = axisPlaneIntersection(cylinder, topPlane);
            const center2d = worldToPlane(topPlane, center3d);
            const diameter = 2 * cylinder.radius;
            const isBearing = definition.autoDetectBearings &&
                    abs(diameter - 14 * millimeter) <= definition.diameterTolerance;
            const isSelected = queryContains(context, definition.loadBearingHoles, holeFace);
            const isFourMillimeter =
                    abs(diameter - 4 * millimeter) <= definition.diameterTolerance;

            if (isBearing || isSelected)
            {
                protectedHoles = append(protectedHoles, {
                            "center" : center3d,
                            "radius" : cylinder.radius
                        });
                skCircle(ringSketch, "ring" ~ guideIndex, {
                            "center" : center2d,
                            "radius" : cylinder.radius + definition.ringWidth
                        });
                for (var spoke = 0; spoke < 5; spoke += 1)
                {
                    const angle = definition.starRotation + spoke * 72 * degree;
                    const direction2d = vector(cos(angle), sin(angle));
                    addLine(ribSketch, "star" ~ guideIndex ~ "_" ~ spoke,
                            center2d,
                            center2d + direction2d * (definition.webSpan / 2));
                }
            }
            else if (isFourMillimeter)
            {
                const carrierDirection = vector(cos(definition.starRotation),
                        sin(definition.starRotation));
                addLine(ribSketch, "carrier" ~ guideIndex,
                        center2d - carrierDirection * (definition.webSpan / 2),
                        center2d + carrierDirection * (definition.webSpan / 2));
            }
            guideIndex += 1;
        }

        skSolve(ribSketch);
        skSolve(ringSketch);

        if (definition.previewOnly)
        {
            reportFeatureInfo(context, id,
                    "Guide preview only: disable Preview guides only to cut the plate.");
            return;
        }

        const cutCopyId = id + "cutVolumeCopy";
        opPattern(context, cutCopyId, {
                    "entities" : definition.plate,
                    "transforms" : [identityTransform()],
                    "instanceNames" : ["PocketVolume"]
                });
        var cutVolume = qUnion(evaluateQuery(context,
                qCreatedBy(cutCopyId, EntityType.BODY)));

        var keepBodies = [];
        const perimeterEdges = outerPerimeterEdges(context, cutVolume, topPlane);
        if (isQueryEmpty(context, perimeterEdges))
            throw regenError("Could not identify the outer top perimeter.", ["topFace"]);
        const borderResult = makeRibSolids(context, id + "edgeBorder",
                perimeterEdges, inward, thickness + 1 * millimeter,
                2 * definition.borderWidth);
        for (var body in borderResult.bodies)
            keepBodies = append(keepBodies, body);
        if (size(borderResult.bodies) == 0)
            throw regenError(
                    "Could not construct the retained edge border from the outer perimeter.",
                    ["borderWidth"], perimeterEdges);
        if (borderResult.failed > 0)
            reportFeatureWarning(context, id,
                    "Skipped " ~ borderResult.failed ~
                    " outer perimeter edges which could not form border solids.");

        const ribEdges = qCreatedBy(ribSketchId, EntityType.EDGE);
        if (!isQueryEmpty(context, ribEdges))
        {
            const automaticResult = makeRibSolids(context, id + "automaticRib",
                    ribEdges, inward, thickness + 1 * millimeter, definition.ribWidth);
            for (var body in automaticResult.bodies)
                keepBodies = append(keepBodies, body);
            if (size(automaticResult.bodies) == 0)
                throw regenError("Could not create any automatic rib solids.");
            if (automaticResult.failed > 0)
                reportFeatureWarning(context, id,
                        "Skipped " ~ automaticResult.failed ~
                        " automatic guide edges which could not form ribs.");
        }

        if (!isQueryEmpty(context, definition.extraRibs))
        {
            const extraResult = makeRibSolids(context, id + "extraRib",
                    definition.extraRibs, inward, thickness + 1 * millimeter,
                    definition.ribWidth);
            for (var body in extraResult.bodies)
                keepBodies = append(keepBodies, body);
            if (extraResult.failed > 0)
                reportFeatureWarning(context, id,
                        "Skipped " ~ extraResult.failed ~
                        " selected extra-rib edges which could not be extruded.");
        }

        var bossIndex = 0;
        for (var protectedHole in protectedHoles)
        {
            const bossId = id + ("protectedBoss" ~ bossIndex);
            fCylinder(context, bossId, {
                        "topCenter" : protectedHole.center - inward * 1 * millimeter,
                        "bottomCenter" : protectedHole.center +
                                inward * (thickness + 1 * millimeter),
                        "radius" : protectedHole.radius + definition.ringWidth
                    });
            keepBodies = append(keepBodies, qCreatedBy(bossId, EntityType.BODY));
            bossIndex += 1;
        }

        if (size(keepBodies) > 0)
        {
            const retainedResult = subtractRetainedSolids(context,
                    id + "protectRetainedSolid", cutVolume, keepBodies);
            cutVolume = retainedResult.target;
            if (retainedResult.failed > 0)
                throw regenError(
                        "Could not apply " ~ retainedResult.failed ~
                        " retained border, rib, or protected-ring solids. " ~
                        "Inspect overlapping guide geometry or increase broad web span.");
            if (isQueryEmpty(context, cutVolume))
                throw regenError(
                        "No pocket regions remain after applying the edge border, ribs, and protected-hole rings. " ~
                        "Reduce one of those retained widths or increase broad web span.");
        }

        var plateTarget = definition.plate;
        var failedPockets = [];
        var appliedPockets = 0;
        var pocketIndex = 0;
        for (var pocketBody in evaluateQuery(context, cutVolume))
        {
            const trackedPlate = startTracking(context, plateTarget);
            try
            {
                opBoolean(context, id + ("cutLighteningPocket" ~ pocketIndex), {
                            "targets" : plateTarget,
                            "tools" : pocketBody,
                            "operationType" : BooleanOperationType.SUBTRACTION
                        });
                plateTarget = qUnion([plateTarget, trackedPlate]);
                appliedPockets += 1;
            }
            catch
            {
                failedPockets = append(failedPockets, pocketBody);
            }
            pocketIndex += 1;
        }
        if (size(failedPockets) > 0)
        {
            opDeleteBodies(context, id + "deleteUncutPocketTools", {
                        "entities" : qUnion(failedPockets)
                    });
            reportFeatureWarning(context, id,
                    "Left " ~ size(failedPockets) ~
                    " geometrically invalid pocket regions solid to avoid a non-manifold result.");
        }
        if (appliedPockets == 0)
            throw regenError(
                    "No valid pocket regions could be subtracted. Inspect the guide intersections and plate topology.");
        reportFeatureInfo(context, id,
                "Applied " ~ appliedPockets ~
                " pocket regions. Inspect all ribs and openings before CAM.");

        if (!definition.keepGuides)
        {
            opDeleteBodies(context, id + "deleteGuides", {
                        "entities" : qUnion([
                                    qCreatedBy(ribSketchId, EntityType.BODY),
                                    qCreatedBy(ringSketchId, EntityType.BODY)
                                ])
                    });
        }
    });
