import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('surya_report_test', ROOT / 'services/yoga/surya_namaskar.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class ReportSimilarityTests(unittest.TestCase):
    def row(self,key='elbow',side='left',delta=0,step=2,**updates):
        reference = m.RESEARCH_ELBOW_MEANS[step-1] if key=='elbow' else m.RESEARCH_KNEE_MEANS.get(step,5)
        value=180-reference-delta
        row=dict(measurement=key,label=key,side=side,source='world_landmarks',median_degrees=value,min_degrees=value-1,max_degrees=value+1,sample_count=10,span_seconds=.9,coverage_percent=100,variant=None)
        row.update(updates)
        return row
    def compare(self,rows,step=2,variants=None):
        return m.SuryaNamaskarTracker._compare_report_reference(step,dict(rows=rows,variants=variants or []))
    def test_formula_endpoints_and_scale(self):
        for delta,score in ((0,100),(4.5,90),(22.5,50),(45,0),(60,0),(-22.5,50)):
            with self.subTest(delta=delta):
                self.assertEqual(self.compare([self.row(delta=delta)])['similarity']['percent'],score)
    def test_equal_weight_per_joint_not_per_side(self):
        rows=[self.row(side='left'),self.row(side='right'),self.row('knee',delta=45)]
        s=self.compare(rows)['similarity']
        self.assertEqual(s['percent'],50);self.assertEqual(s['compared_joints'],2)
    def test_missing_reference_excluded(self):
        s=self.compare([self.row(step=1),self.row('knee',step=1)],step=1)['similarity']
        self.assertEqual(s['percent'],100);self.assertEqual(s['compared_joints'],1);self.assertEqual(s['expected_joints'],2)
    def test_missing_and_poor_data_never_zero(self):
        for changes in ({'source':'image_xy_relative_z'},{'median_degrees':None},{'sample_count':1},{'span_seconds':.1},{'coverage_percent':20},{'min_degrees':0}):
            with self.subTest(changes=changes):self.assertIsNone(self.compare([self.row(**changes)])['similarity']['percent'])
        self.assertIsNone(self.compare([])['similarity']['percent'])
    def test_plank_uses_project_reference(self):
        rows=[self.row(key,median_degrees=171,min_degrees=170,max_degrees=172,variant='plank') for key in ('elbow','knee','v_angle')]
        result=self.compare(rows,5,['plank'])
        self.assertIsNone(result['source_url']);self.assertEqual(result['similarity']['percent'],80);self.assertEqual(result['similarity']['expected_joints'],3)
    def test_mixed_variant_not_scored(self):
        self.assertIsNone(self.compare([self.row()],5,['plank','mountain'])['similarity']['percent'])
    def test_tracking_duration_unchanged(self):self.assertEqual(m.POSE_HOLD_SECONDS,3)
    def test_no_research_percentage_claim(self):
        result=self.compare([self.row()])
        self.assertIn('project-defined',result['note']);self.assertIn('not a validated',result['note'])

if __name__=='__main__':unittest.main()
