import tempfile
import unittest
from pathlib import Path
import numpy as np
from PIL import Image
from backend import layer_compound as cp, layer_assembly as la, layer_rebuild as rb


class Compound(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.paths=[Path(t.name)/('picture-%d.png'%n) for n in range(2)]
        # Contrasting colors and a completely transparent half.
        Image.new('RGB',(40,22),(0,0,200)).save(self.paths[0])
        top=Image.new('RGBA',(20,12),(100,0,0,255))
        top.paste((0,0,0,0),(10,0,20,12))
        top.save(self.paths[1])
        self.r=dict(version=2,frames=3,width=40,height=22,fps=[30,1],
                    layers=[dict(src=0),dict(src=1,box=[[0,0,20,12],[5,0,20,12],[10,2,20,12]])])
        self.shot=dict(source='v',locked=False,offset=0,start=0,end=3)
        self.ref=dict(mode='recipe',source='a',master={'original':'not returned'},extra=[{}])
        self.row=dict(doc={},origins=dict(v=la.store(self.ref,self.r,['blue','alpha'])))
    def test_frame_equivalence(self):
        full=list(cp.frames(self.paths,self.r))
        self.assertEqual(full[0][1,1].tolist(),[0,0,100])
        self.assertEqual(full[0][1,11].tolist(),[200,0,0])
        self.assertEqual(full[2][1,1].tolist(),[200,0,0])
        self.assertTrue(np.array_equal(full[2],next(cp.frames(self.paths,self.r,[2]))))
    def test_partial_outside(self):
        self.r['layers'][1].update(box=[-4,0,20,12],opacity=.5)
        self.assertEqual(next(cp.frames(self.paths,self.r))[2,1].tolist(),[100,0,50])
    def test_sanitized(self):
        self.assertNotIn('not returned',str(rb.public(self.row)))
    def test_immutable(self):
        before=self.ref['recipe']
        spec=la.adjusted(None,self.row,self.shot,dict(op='set',index=1,edit=dict(dx=4)))
        self.assertNotEqual(spec['recipe'],before)
        self.assertEqual(self.ref['recipe'],before)
        self.assertEqual(next(cp.frames(self.paths,rb.unpack(spec['recipe'])))[2,0].tolist(),[200,0,0])
    def test_privacy(self):
        self.r['layers'][0]['screen']=dict(private=True)
        la.store(self.ref,self.r,['blue','alpha'])
        with self.assertRaises(ValueError):
            la.adjusted(None,self.row,self.shot,dict(op='set',index=0,edit=dict(opacity=0)))
    def test_invalid_transforms(self):
        for patch in [dict(zoom=20),dict(opacity=-1),dict(dx=float('nan')),dict(path='no')]:
            with self.assertRaises(ValueError):
                la.adjusted(None,self.row,self.shot,dict(op='set',index=1,edit=patch))
    def test_locked(self):
        with self.assertRaises(ValueError):
            la.adjusted(None,self.row,dict(self.shot,locked=True),dict(op='mask'))
    def test_discontinuous(self):
        for layer in self.r['layers']:layer.update(start=1)
        self.assertRaises(ValueError,cp.validate,self.paths,self.r)
    def test_bad_source(self):
        self.r['layers'][0]['src']=4
        self.assertRaises(ValueError,cp.validate,self.paths,self.r)
    def test_mask(self):
        spec=la.adjusted(None,self.row,self.shot,dict(op='mask'))
        self.assertTrue(spec['parts']['layers'][-1]['user'])
        row=dict(self.row,origins=dict(v=spec))
        new=la.adjusted(None,row,self.shot,dict(op='set',index=2,box=[3,1,14,10]))
        full=next(cp.frames(self.paths,rb.unpack(new['recipe'])))
        self.assertEqual(full[4,3].tolist(),full[4,16].tolist())
        removed=la.adjusted(None,row,self.shot,dict(op='remove',index=2))
        self.assertEqual(rb.unpack(removed['recipe']),self.r)
    def test_retime(self):
        self.r['layers'][0]['ids']=[10,15,20]
        la.store(self.ref,self.r,['blue','alpha'])
        new=la.adjusted(None,self.row,self.shot,dict(op='set',index=0,edit=dict(speed=.5,tail=.5)))
        layer=rb.unpack(new['recipe'])['layers'][0]
        self.assertEqual(layer['ids'],[10,10,15])
        self.assertEqual(layer['originalIds'],[10,15,20])
    def test_missing_frame(self):
        self.r['layers'][0]['ids']=[0,1]
        self.assertRaises(ValueError,cp.validate,self.paths,self.r)
    def test_origin_access(self):
        row=dict(self.row,doc=dict(items=[dict(self.shot,kind='video',id='shot')]))
        self.assertRaises(ValueError,rb.compare,'id',row,'shot',0)
