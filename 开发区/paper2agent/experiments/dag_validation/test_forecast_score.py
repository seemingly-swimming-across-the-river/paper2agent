import hashlib
import json
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest
import numpy as np
from forecast_score import score,digest

class ForecastScoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.p=self.root/'pred.npz';self.t=self.root/'truth.npz'
        self.pred=np.array([[[1,2],[3,4]],[[5,6],[7,8]]],dtype=float)
        self.truth=np.zeros((2,2,2));self.ids=['a','b'];self.channels=['x','y'];self.scale='train-scaler-hash'
        self.protocol={'version':'1.0.0','sample_ids':self.ids,'channel_ids':self.channels,'horizon':2,'scale_id':self.scale,
                       'reduction':'mean_all_samples_horizons_channels','evidence_kind':'synthetic_known_answer'}
        self.write(self.p,self.pred);self.write(self.t,self.truth)
    def write(self,path,values,ids=None,channels=None,scale=None):
        np.savez(path,values=values,sample_ids=np.array(ids if ids is not None else self.ids),channel_ids=np.array(channels or self.channels),scale_id=np.array(scale or self.scale))
    def lock(self):
        return {'prediction_sha256':digest(self.p),'truth_sha256':digest(self.t),'protocol_sha256':hashlib.sha256(json.dumps(self.protocol,sort_keys=True,separators=(',',':')).encode()).hexdigest()}
    def run_score(self):return score(self.p,self.t,self.protocol,self.lock())
    def test_known_answer_independent_rational_reduction(self):
        got=self.run_score();self.assertEqual(got['mse'],float(sum(Fraction(i*i,8) for i in range(1,9))));self.assertEqual(got['mae'],4.5);self.assertEqual(got['elements'],8)
    def test_reorders_samples_by_id(self):
        self.write(self.t,self.pred);self.write(self.p,self.pred[::-1],ids=['b','a']);self.assertEqual(self.run_score()['mse'],0)
    def test_duplicate_missing_extra_and_channel_order_rejected(self):
        for ids in [['a','a'],['a','c']]:
            self.write(self.p,self.pred,ids=ids)
            with self.assertRaises(ValueError):self.run_score()
        self.write(self.p,self.pred,channels=['y','x'])
        with self.assertRaises(ValueError):self.run_score()
    def test_nonfinite_shape_and_scale_rejected(self):
        for value in [float('nan'),float('inf')]:
            x=self.pred.copy();x[0,0,0]=value;self.write(self.p,x)
            with self.assertRaises(ValueError):self.run_score()
        self.write(self.p,self.pred[:,:1])
        with self.assertRaises(ValueError):self.run_score()
        self.write(self.p,self.pred,scale='raw')
        with self.assertRaises(ValueError):self.run_score()
    def test_lock_covers_prediction_truth_and_protocol(self):
        lock=self.lock();self.write(self.t,self.pred)
        with self.assertRaises(ValueError):score(self.p,self.t,self.protocol,lock)
        lock=self.lock();self.protocol['horizon']=1
        with self.assertRaises(ValueError):score(self.p,self.t,self.protocol,lock)
    def test_float32_input_accumulates_in_float64(self):
        self.write(self.p,self.pred.astype('float32'));self.assertEqual(self.run_score()['mse'],25.5)

if __name__=='__main__':unittest.main()
