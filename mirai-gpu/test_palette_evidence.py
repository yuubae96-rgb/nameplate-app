"""These evidence tests require NumPy only; video tests live separately."""
import unittest
import numpy as np
from palette_evidence import UniformPaletteEvidence, fill_uniform_surfaces


class PaletteEvidenceTests(unittest.TestCase):
    def test_distinct_frames_are_required(self):
        e=UniformPaletteEvidence()
        e.observe(4,0,np.full((10,2),128))
        e.observe(4,0,np.full((10,2),128))
        self.assertEqual(e.palettes(),{})
        e.observe(4,2,np.full((10,2),129))
        self.assertIn(4,e.palettes())

    def test_single_colored_rim_pixel_disqualifies_object(self):
        e=UniformPaletteEvidence()
        pixels=np.full((100,2),128.); pixels[-1]=(180,160)
        e.observe(4,0,pixels); e.observe(4,2,pixels)
        self.assertEqual(e.palettes(),{})

    def test_temporal_color_change_disqualifies_object(self):
        e=UniformPaletteEvidence()
        e.observe(4,0,np.full((10,2),128))
        e.observe(4,2,np.full((10,2),160))
        self.assertEqual(e.palettes(),{})

    def test_fill_stays_inside_object_and_keeps_mapped_pixels(self):
        e=UniformPaletteEvidence()
        e.observe(4,0,np.full((10,2),130))
        e.observe(4,2,np.full((10,2),130))
        labels=np.array([[4,4,5],[4,0,5]])
        painted=np.zeros((2,3),bool); painted[0,0]=True
        chroma=np.full((2,3,2),128.); chroma[0,0]=(131,130)
        before=chroma.copy()
        used=fill_uniform_surfaces(chroma,painted,labels,e.palettes())
        self.assertEqual(used[0]['filled_pixels'],2)
        self.assertTrue(painted[labels==4].all())
        self.assertFalse(painted[labels!=4].any())
        np.testing.assert_array_equal(chroma[0,0],before[0,0])
        np.testing.assert_array_equal(chroma[labels!=4],before[labels!=4])

    def test_current_pattern_contradiction_prevents_fill(self):
        e=UniformPaletteEvidence()
        e.observe(4,0,np.full((10,2),128))
        e.observe(4,2,np.full((10,2),128))
        chroma=np.array([[[180.,160.],[128.,128.]]])
        painted=np.array([[True,False]]); labels=np.array([[4,4]])
        self.assertEqual(fill_uniform_surfaces(chroma,painted,labels,e.palettes()),[])
        self.assertFalse(painted[0,1])


if __name__=='__main__':
    unittest.main(verbosity=2)
