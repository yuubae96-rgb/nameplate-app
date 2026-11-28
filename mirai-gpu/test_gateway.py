"""Check that additive quality reporting keeps the gateway authenticated."""
import importlib
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.origin='https://example.invalid'
        self.key='x'*32
        self.job='a'*32
        self.blobs={}
        self.bucket=MagicMock()
        def blob(name):
            if name not in self.blobs:
                self.blobs[name]=MagicMock()
                self.blobs[name].exists.return_value=False
            return self.blobs[name]
        self.bucket.blob.side_effect=blob
        with patch.dict(os.environ,{'MIRAI_WEB_ORIGIN':self.origin,'MIRAI_RUN_JOB':'projects/test/locations/test/jobs/test','MIRAI_ACCESS_KEY':self.key,'MIRAI_BUCKET':'test'}), patch('google.auth.default',return_value=(MagicMock(),None)), patch('google.cloud.storage.Client') as storage:
            storage.return_value.bucket.return_value=self.bucket
            sys.modules.pop('cloud_web',None)
            self.module=importlib.import_module('cloud_web')
        self.client=self.module.app.test_client()
        self.headers={'Origin':self.origin,'Authorization':'Bearer '+self.key}

    def test_quality_endpoint_requires_authentication(self):
        reply=self.client.get('/jobs/'+self.job+'/quality',headers={'Origin':self.origin})
        self.assertEqual(reply.status_code,401)
        self.bucket.blob.assert_not_called()
        reply=self.client.get('/jobs/'+self.job+'/quality',headers={'Origin':'https://other.invalid','Authorization':'Bearer '+self.key})
        self.assertEqual(reply.status_code,403)

    def test_legacy_completion_still_requires_review(self):
        self.module.job_files(self.job)[-1].exists.return_value=True
        reply=self.client.get('/jobs/'+self.job,headers=self.headers)
        self.assertEqual(reply.status_code,200)
        self.assertEqual(reply.json,{'state':'completed','reviewRequired':True,'qualityReportAvailable':False})

    def test_report_content_and_cors(self):
        report=self.bucket.blob('web-jobs/'+self.job+'/colored.quality.json')
        report.exists.return_value=True
        report.download_as_bytes.return_value=json.dumps({'automatic_checks_passed':True,'manual_review_required':True}).encode()
        reply=self.client.get('/jobs/'+self.job+'/quality',headers=self.headers)
        self.assertEqual(reply.status_code,200)
        self.assertTrue(reply.json['manual_review_required'])
        self.assertEqual(reply.headers['Access-Control-Allow-Origin'],self.origin)
        self.assertEqual(reply.headers['Cache-Control'],'no-store')

    def test_invalid_job_id_is_rejected(self):
        reply=self.client.get('/jobs/not-a-job/quality',headers=self.headers)
        self.assertEqual(reply.status_code,404)
        self.bucket.blob.assert_not_called()


if __name__=='__main__':
    unittest.main(verbosity=2)
