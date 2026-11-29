"""Exercise real FFmpeg preparation/export while substituting AI/GPU evidence.

This checks orchestration, frame counts, shot isolation and audio, not AI quality.
"""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import export_video


class ExportIntegrationTests(unittest.TestCase):
    def test_two_shots_keep_distinct_colors_frames_and_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/'source.mp4'; output=root/'out.mp4'
            yy,xx=np.mgrid[:96,:128]
            texture=((xx*7+yy*11)%30).astype(np.uint8)
            frames=[]
            for offset in (30,190):
                frame=cv2.cvtColor(texture+offset,cv2.COLOR_GRAY2BGR)
                frames.extend([frame]*60)
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','rawvideo','-pix_fmt','bgr24',
                            '-s','128x96','-r','30','-i','pipe:0','-f','lavfi','-i','sine=frequency=600:duration=4',
                            '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-t','4',str(source)],
                           input=b''.join(f.tobytes() for f in frames),check=True)
            def colors(manifest_path, destination, endpoint, reference_cache=None):
                destination.mkdir()
                manifest=json.loads(manifest_path.read_text())
                self.assertEqual(len(manifest['shots']),2)
                result={'shots':[]}
                for i,shot in enumerate(manifest['shots']):
                    self.assertGreaterEqual(len(shot['references']),36)
                    references=[]
                    for ref in shot['references']:
                        image=cv2.imread(str(manifest_path.parent/ref['image']))
                        lab=cv2.cvtColor(image,cv2.COLOR_BGR2LAB)
                        lab[:,:,1:]=(145,145) if i==0 else (110,140)
                        name=f'{i}-{ref["frame"]}.png'
                        self.assertTrue(cv2.imwrite(str(destination/name),cv2.cvtColor(lab,cv2.COLOR_LAB2BGR)))
                        references.append({'frame':ref['frame'],'image':name})
                    result['shots'].append({**shot,'references':references})
                return result
            def masks(prepared, shot, models, directory):
                directory.mkdir()
                for index in range(shot['end_exclusive']-shot['start']):
                    np.savez_compressed(directory/f'{index:08d}.npz',**{'1':np.ones((96,128),bool)})
                return {1:'clothing'}
            with patch.object(export_video,'color_references',side_effect=colors), patch('gpu_tracking.load_models',return_value=object()), patch('tracked_export.cache_masks',side_effect=masks):
                export_video.export(source,output,'unused')
            summary=json.loads(output.with_suffix('.quality.json').read_text())
            records=[json.loads(line) for line in output.with_suffix('.quality.jsonl').read_text().splitlines()]
            self.assertEqual(summary['frames_checked'],120)
            self.assertEqual([r['frame'] for r in records],list(range(120)))
            self.assertTrue(all(r['passed'] for r in records))
            self.assertTrue(summary['manual_review_required'])
            self.assertFalse(summary['semantic_color_accuracy_verified'])
            metadata=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(output)]))
            self.assertTrue(any(s['codec_type']=='audio' for s in metadata['streams']))
            cap=cv2.VideoCapture(str(output)); medians=[]
            for index in range(120):
                ok,frame=cap.read(); self.assertTrue(ok)
                if index in (30,90):
                    medians.append(np.median(cv2.cvtColor(frame,cv2.COLOR_BGR2LAB)[:,:,1:],axis=(0,1)))
            self.assertFalse(cap.read()[0]); cap.release()
            self.assertGreater(float(np.linalg.norm(medians[0]-medians[1])),20)


if __name__=='__main__':
    unittest.main(verbosity=2)
