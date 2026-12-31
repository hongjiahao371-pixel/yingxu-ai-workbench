"""Timeline-only checks; no source media, DB, server or model required."""
import json
import unittest
from backend import layer_doc as ld
from backend.layer_effects import sample


def arrange(doc,op,**args):
    return ld.apply(doc,dict(action='arrange',command=dict(op=op,**args),version=doc['version']))


def apply(doc,action='edit',**args):
    return ld.apply(doc,dict(action=action,version=doc['version'],**args))


def find(doc,key):
    return next(i for i in doc['items'] if i['id']==key)


def fixture():
    return ld.make(width=1920,height=1080,fps=30000/1001,frames=100,direct=True,
        media={'cam':dict(kind='video',frames=200),'a':dict(kind='audio',frames=100)},
        items=[dict(id='v1',kind='video',source='cam',offset=3,start=0,end=50),
               dict(id='v2',kind='video',source='cam',offset=80,start=50,end=100),
               dict(id='voice',kind='voice',source='a',start=0,end=100),
               dict(id='txt',kind='caption',start=12,end=21),
               dict(id='hit',kind='fx',source='a',start=16,end=20),
               dict(id='hit2',kind='fx',source='a',start=23,end=60),
               dict(id='label',kind='label',start=34,end=64),
               dict(id='arc',kind='ring',start=20,end=60,
                    track=[[x,300,40,40,0,1] for x in range(20,60)],arcs=[[x,x+130] for x in range(20,60)]),
               dict(id='panel',kind='overlay',source='cam',start=20,end=60,offset=80,fadeIn=3,fadeOut=6,
                    keyframes=[[0,0,0,1,0,1,'smooth'],[40,4,80,1,0,1,'out']])])


class TestArrange(unittest.TestCase):
    def test_linked_move(self):
        d=arrange(fixture(),'group',ids=['txt','hit'])
        e=arrange(d,'move',ids=['txt'],delta=8)
        self.assertEqual([find(e,k)['start'] for k in ('hit','txt','voice')],[24,20,0])
        self.assertEqual(find(e,'hit')['offset'],0)
        self.assertEqual(apply(e,'undo')['items'],d['items'])
        self.assertEqual(arrange(e,'ungroup',ids=['hit'])['timeline']['groups'],[])
        with self.assertRaises(ValueError):arrange(d,'move',ids=['txt'],delta=-15)
        with self.assertRaises(ValueError):apply(d,ops=[dict(op='split',id='txt',frame=14)])
        with self.assertRaises(ValueError):apply(d,ops=[dict(op='remove',id='txt')])
        with self.assertRaises(ValueError):apply(d,'propose',ops=[dict(op='move',ids=['txt'],delta=2)])

    def test_roll(self):
        d=fixture()
        e=arrange(d,'roll',id='v1',delta=-8)
        self.assertEqual(find(e,'v1')['end'],42)
        self.assertEqual(find(e,'v2')['start'],42)
        self.assertEqual(find(e,'v2')['offset'],72)
        self.assertEqual(d['items'][2:],e['items'][2:])
        with self.assertRaises(ValueError):arrange(d,'roll',id='v2',delta=2)
        find(d,'v2')['offset']=0
        with self.assertRaises(ValueError):arrange(d,'roll',id='v1',delta=-1)

    def test_ripple_preserves_motion_track_and_offsets(self):
        d=fixture()
        for op in [dict(op='delete',start=28,end=36),dict(op='insert',at=28,length=9,source='cam',offset=40)]:
            e=arrange(d,**op)
            shift=9 if op['op']=='insert' else -8
            first=28 if shift>0 else 36
            self.assertEqual(e['frames'],100+shift)
            at=lambda k,f:next(i for i in e['items'] if i['kind']==k and i['start']<=f<i['end'])
            left,right=at('overlay',27),at('overlay',first+shift)
            self.assertEqual((left['fadeIn'],left['fadeOut'],right['fadeIn'],right['fadeOut']),(3,0,0,6))
            if shift>0:
                self.assertEqual(at('video',29)['offset'],40)
                self.assertFalse(any(i['kind']=='voice' and i['start']<=30<i['end'] for i in e['items']))
            for old in range(first,60):
                f=old+shift
                a=at('ring',f)
                self.assertEqual(a['track'][f-a['start']][0],old)
                self.assertEqual(a['arcs'][f-a['start']],[old,old+130])
                self.assertEqual(sample(find(d,'panel')['keyframes'],old-20),
                                 sample(right['keyframes'],f-right['start']))
                self.assertEqual(right['offset']+f-right['start'],80+old-20)
                v=at('voice',f)
                self.assertEqual(v['offset']+f-v['start'],old)
            undo=apply(json.loads(json.dumps(e)),'undo')
            redo=apply(undo,'redo')
            for k in ('frames','items'):
                self.assertEqual(undo[k],d[k])
                self.assertEqual(redo[k],e[k])

    def test_lock_and_validation(self):
        d=fixture()
        d['schema']=52
        find(d,'voice')['locked']=True
        initial=json.dumps(d)
        for c in [dict(op='delete',start=10,end=23),dict(op='delete',start=0,end=100),
                  dict(op='insert',at=5,offset=0,source='cam',length=10),
                  dict(op='move',ids=['voice','txt'],delta=1),dict(op='move',ids=['txt'],delta=True),
                  dict(op='lane',ids=['v1'],name='x')]:
            with self.assertRaises(ValueError):arrange(d,**c)
        self.assertEqual(json.dumps(d),initial)
        find(d,'voice')['locked']=False
        with self.assertRaises(ValueError):arrange(d,'insert',at=60,length=29,offset=190,source='cam')
        with self.assertRaises(ValueError):arrange(d,'delete',start=20,end=21)
        with self.assertRaises(ValueError):arrange(d,'insert',at=40,length=20,offset=0,source='a')
        self.assertEqual(arrange(d,'insert',at=100,length=12,offset=0,source='cam')['frames'],112)

    def test_lane_membership(self):
        d=arrange(fixture(),'lane',ids=['hit','hit2'],name='拟音')
        e=apply(d,ops=[dict(op='split',id='hit2',frame=30)])
        self.assertEqual(len(e['timeline']['lanes'][0]['ids']),3)
        f=arrange(e,'unlane',ids=['hit'])
        self.assertEqual(len(f['timeline']['lanes'][0]['ids']),2)
        g=arrange(f,'delete',start=15,end=65)
        self.assertEqual(g['timeline']['lanes'],[])
        self.assertEqual(apply(g,'undo')['timeline'],f['timeline'])
        self.assertNotIn('timeline',apply(d,'undo'))
        self.assertEqual(apply(apply(d,'undo'),'redo')['timeline'],d['timeline'])

    def test_ai_must_recheck_after_ripple(self):
        d=apply(fixture(),'propose',ops=[dict(op='set',id='label',fields={'text':'快速回放'})])
        e=arrange(d,'delete',start=72,end=76)
        self.assertTrue(e['proposals'][0]['conflicts'])
        with self.assertRaises(ValueError):apply(e,'accept',id=e['proposals'][0]['id'])
        self.assertFalse(apply(e,'undo')['proposals'][0]['conflicts'])
