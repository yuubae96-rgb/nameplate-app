"""CPU regression tests for contour isolation, evidence gaps and export gating."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from mask_transfer import render, frame_quality, partition, fill_contour_gaps
from prepare_video import reference_indices
from gpu_tracking import box_iou


def fixture():
    yy,xx=np.mgrid[:96,:128]
    gray=(80+(xx*7+yy*11)%80).astype(np.uint8)
    frame=cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR)
    mask=np.zeros(gray.shape,bool)
    mask[20:75,30:85]=True
    color=np.full((*gray.shape,2),128,np.uint8)
    color[mask]=(170,155)
    return frame,mask,(gray,color)


class PipelineTests(unittest.TestCase):
    def test_reference_density_and_short_shots(self):
        for n in (1,12,35,36,37,600,2000):
            indices=reference_indices(100,100+n)
            self.assertEqual(len(indices),len(set(indices)))
            self.assertGreaterEqual(len(indices),min(n,36))
            self.assertEqual(indices[0],100)
            self.assertEqual(indices[-1],99+n)
            self.assertTrue(all(b-a<=12 for a,b in zip(indices,indices[1:])))

    def test_nested_regions_prioritize_face(self):
        frame,face,_=fixture()
        person=np.ones(face.shape,bool)
        result=partition({1:person,2:face},face.shape)
        self.assertTrue((result[face]==2).all())
        self.assertTrue((result[~face]==1).all())

    def test_no_chroma_leak_across_contour(self):
        frame,mask,reference=fixture()
        out,painted,labels=render(frame,[(reference,0,1.)],{1:mask},{0:{1:mask}}, {})
        actual=cv2.cvtColor(out,cv2.COLOR_BGR2LAB).astype(float)
        self.assertLess(float(np.abs(actual[~mask,1:]-128).max()),3)
        self.assertGreater(float(actual[mask,1].mean()),150)
        self.assertTrue(frame_quality(frame,out,painted,labels,{1:'lantern'})['passed'])

    def test_object_identity_mismatch_is_not_painted(self):
        frame,mask,reference=fixture()
        out,painted,labels=render(frame,[(reference,0,1.)],{2:mask},{0:{1:mask}}, {})
        self.assertFalse(painted[mask].any())
        self.assertTrue(np.array_equal(out[mask],frame[mask]))
        self.assertFalse(frame_quality(frame,out,painted,labels,{2:'lantern'})['passed'])

    def test_blue_skin_and_gray_reversion_fail(self):
        frame,mask,reference=fixture()
        lab=cv2.cvtColor(frame,cv2.COLOR_BGR2LAB)
        lab[mask,2]=100
        output=cv2.cvtColor(lab,cv2.COLOR_LAB2BGR)
        labels=mask.astype(np.int32)
        report=frame_quality(frame,output,np.ones(mask.shape,bool),labels,{1:'human face'})
        self.assertIn('object_1_blue_skin',report['reasons'])
        report=frame_quality(frame,frame,np.ones(mask.shape,bool),labels,{1:'lantern'},anchors={1:np.array([170,155])})
        self.assertIn('object_1_missing_color',report['reasons'])

    def test_degenerate_boxes(self):
        self.assertEqual(box_iou([0,0,0,0],[0,0,0,0]),0)

    def test_contour_gap_fill_is_local_and_does_not_cross_objects(self):
        color=np.full((20,20,2),128,np.float32); painted=np.zeros((20,20),bool)
        labels=np.zeros((20,20),np.int32); labels[2:18,2:10]=1; labels[2:18,10:18]=2
        painted[labels==1]=True; color[labels==1]=(170,150)
        painted[7:9,6:8]=False; color[7:9,6:8]=128
        count=fill_contour_gaps(color,painted,labels,np.full((20,20),120,np.uint8),radius=2)
        self.assertEqual(count,4)
        self.assertTrue(painted[7:9,6:8].all())
        self.assertFalse(painted[labels==2].any())
        self.assertTrue((color[labels==2]==128).all())

    def test_stabilization_does_not_cancel_pattern_chroma(self):
        frame,mask,reference=fixture()
        gray,color=reference
        patch_mask=mask.copy(); patch_mask[40:,:]=False
        color[patch_mask]=(148,143)
        audit={}
        out,painted,labels=render(frame,[(reference,0,1.)],{1:mask},{0:{1:mask}},
                                 {1:np.array([150.,140.])},target_frame=0,audit=audit)
        report=frame_quality(frame,out,painted,labels,{1:'kimono'},expected_colored=audit['expected_colored'])
        self.assertTrue(report['passed'],report)
        lab=cv2.cvtColor(out,cv2.COLOR_BGR2LAB).astype(float)
        self.assertGreater(float(np.linalg.norm(lab[patch_mask,1:]-128,axis=1).min()),5)

    def test_white_motifs_are_preserved_but_lost_expected_color_fails(self):
        frame,mask,reference=fixture()
        gray,color=reference
        neutral=mask.copy(); neutral[45:,:]=False
        color[neutral]=128
        audit={}
        out,painted,labels=render(frame,[(reference,0,1.)],{1:mask},{0:{1:mask}},
                                 {1:np.array([180.,165.])},target_frame=0,audit=audit)
        lab=cv2.cvtColor(out,cv2.COLOR_BGR2LAB).astype(float)
        self.assertLess(float(np.abs(lab[neutral,1:]-128).max()),3)
        report=frame_quality(frame,out,painted,labels,{1:'kimono'},anchors={1:np.array([180.,165.])},expected_colored=audit['expected_colored'])
        self.assertTrue(report['passed'],report)
        lost=out.copy(); lost[audit['expected_colored']]=frame[audit['expected_colored']]
        report=frame_quality(frame,lost,painted,labels,{1:'kimono'},expected_colored=audit['expected_colored'])
        self.assertIn('missing_expected_color',report['reasons'])

    def test_failed_frame_is_repaired_and_logged(self):
        import export_video
        from tracked_export import read_masks
        frame,mask,reference=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            video=root/'shot.avi'
            writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'FFV1'),30,(128,96))
            self.assertTrue(writer.isOpened())
            writer.write(frame); writer.release()
            np.savez_compressed(root/'00000000.npz',**{'1':mask})
            lab=cv2.cvtColor(frame,cv2.COLOR_BGR2LAB)
            lab[:,:,1:]=reference[1]
            ok,png=cv2.imencode('.png',cv2.cvtColor(lab,cv2.COLOR_LAB2BGR))
            self.assertTrue(ok)
            bad=(frame,np.zeros(mask.shape,bool),mask.astype(np.int32))
            good=render(frame,[(reference,0,1.)],{1:mask},{0:{1:mask}}, {})
            stream=io.BytesIO(); report=io.StringIO()
            class Process:
                stdin=stream
            with patch('mask_transfer.render',side_effect=[bad,good]), patch.object(export_video,'generate',return_value=png.tobytes()) as generate:
                written=export_video.write_frames(Process(),video,{'start':0,'end_exclusive':1},{0:reference},(128,96),root,{1:'lantern'},report,'unused')
            self.assertEqual(written,1)
            generate.assert_called_once()
            self.assertEqual(len(stream.getvalue()),128*96*3)
            result=json.loads(report.getvalue())
            self.assertTrue(result['passed'])
            self.assertEqual(result['repair_attempts'],1)

    def test_repair_limit_stops_export(self):
        import export_video
        frame,mask,reference=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); video=root/'shot.avi'
            writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'FFV1'),30,(128,96))
            writer.write(frame); writer.release()
            np.savez_compressed(root/'00000000.npz',**{'1':mask})
            class Process:
                stdin=io.BytesIO()
            with patch('mask_transfer.render',return_value=(frame,np.zeros(mask.shape,bool),mask.astype(np.int32))), patch.dict('os.environ',{'MIRAI_MAX_FRAME_REPAIRS':'0'}):
                with self.assertRaisesRegex(ValueError,'failed quality'):
                    export_video.write_frames(Process(),video,{'start':0,'end_exclusive':1},{0:reference},(128,96),root,{1:'lantern'},io.StringIO(),'unused')
            self.assertEqual(len(Process.stdin.getvalue()),0)


if __name__=='__main__':
    unittest.main(verbosity=2)
