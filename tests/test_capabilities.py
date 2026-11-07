import json
import csv
import io
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from portfolio import capabilities as c, devops_apps as ops
from portfolio.db import initialize, connect, SCHEMA
from portfolio.validation import ValidationError, NotFoundError

def enhanced(path, data, function):
    return c.enrich(path, data, function(data))

class AnalysisCapabilities(unittest.TestCase):

    def test_resource_units_and_unknown_totals(self):
        self.assertEqual(c.quantity('500m', 'cpu'), 0.5)
        self.assertEqual(c.quantity('1Gi', 'memory'), 1024)
        self.assertIsNone(c.quantity('-1Gi', 'memory'))
        doc = {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'spec': {'replicas': 3, 'template': {'spec': {'containers': [{'resources': {'requests': {'cpu': '500m', 'memory': '1Gi'}}}]}}}}
        result = enhanced('/api/devops/manifest', {'text': json.dumps(doc)}, ops.manifest)
        self.assertEqual(result['capabilities']['tables'][0]['rows'][-1][1:], [1.5, 'Unknown', 3072.0, 'Unknown'])
if __name__ == '__main__':
    unittest.main()
