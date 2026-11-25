"""Static contract checks for the importable Onshape FeatureScript source."""
from pathlib import Path
import unittest


class OnshapeSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=(Path(__file__).parent/'onshape'/'automatic_rib_lightening.fs').read_text()
        cls.guide=(Path(__file__).parent/'onshape'/'README.md').read_text()

    def test_single_feature_has_user_override_inputs(self):
        self.assertIn('export const automaticRibLightening = defineFeature',self.source)
        self.assertIn('definition.loadBearingHoles is Query',self.source)
        self.assertIn('definition.extraRibs is Query',self.source)
        self.assertIn('definition.previewOnly is boolean',self.source)
        self.assertIn('definition.keepGuides is boolean',self.source)

    def test_feature_builds_stars_carriers_and_pockets(self):
        self.assertIn('spoke < 5',self.source)
        self.assertIn('"carrier" ~ guideIndex',self.source)
        self.assertIn('definition.ringWidth',self.source)
        self.assertIn('opThicken',self.source)
        self.assertIn('BooleanOperationType.SUBTRACTION',self.source)
        self.assertIn('cutLighteningPocket',self.source)
        self.assertIn('outerPerimeterEdges',self.source)
        self.assertIn('2 * definition.borderWidth',self.source)
        self.assertIn('startTracking(context, currentTarget)',self.source)
        self.assertIn('startTracking(context, plateTarget)',self.source)
        self.assertNotIn('opOffsetFace',self.source)

    def test_installation_and_validation_limits_are_documented(self):
        self.assertIn('Feature Studio',self.guide)
        self.assertIn('FeatureScript cannot be compiled',self.guide)
        self.assertIn('not structural analysis',self.guide)
        self.assertIn('Onshape CAM',self.guide)


if __name__=='__main__':
    unittest.main()
