import unittest
from route_eval.assemble import assemble, confirmation_requests


class AssemblyTest(unittest.TestCase):
    def test_combines_lanes_without_pooling_or_inventing_full_run(self):
        lanes=[dict(id=name, **{'from':a,'to':b}) for name,a,b in
               [('A','start','gate'),('B','start','gate'),('X','gate','finish'),('Y','gate','finish')]]
        def path(ids, finishes):
            settings=[] if finishes is None else [dict(conditions={},unresolved_invalid_draws=0,
                sections=[dict(lane_id=k,finishes=v,valid_trials=10) for k,v in zip(ids,finishes)])]
            return dict(id=ids,lane_ids=list(ids),settings=settings)
        report=dict(course_id='test',sweep_id='test',lanes=lanes,
                    paths=[path('AX',[10,2]),path('BY',[3,3]),path('AY',None)])
        result=assemble(report,{})
        self.assertEqual(result['candidate']['planned_route_ids'],['A','Y'])
        self.assertFalse(result['confirmed'])
        self.assertEqual(confirmation_requests(result,'scene',[12],[11])[0]['start'],'course_reset')
        with self.assertRaises(ValueError):
            confirmation_requests(result,'scene',[11],[11])
        self.assertIsNone(assemble(report,{'unknown':True})['candidate'])
