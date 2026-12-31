"""Contract tests independent of video, DB and provider access."""
import copy
import json
import unittest

from backend import layer_doc as ld


def timeline():
    return ld.make(
        width=1920, height=1080, fps=30000 / 1001, frames=1460,
        media={
            'plate': dict(kind='video', frames=1460, name='净底', url='/api/p/plate', path='PRIVATE'),
            'bed': dict(kind='audio', frames=1460, url='/api/p/bed'),
            'take': dict(kind='audio', frames=192, url='/api/p/take'),
        },
        items=[
            dict(id='v1', kind='video', source='plate', start=0, end=577),
            dict(id='v2', kind='video', source='plate', start=577, end=769, offset=577),
            dict(id='v3', kind='video', source='plate', start=769, end=1460, offset=769),
            dict(id='caption', kind='caption', start=577, end=632, text='我的显卡倒是不少'),
            dict(id='tag', kind='label', start=632, end=669, text='3080', focus=['3080']),
            dict(id='ring', kind='ring', start=818, end=863),
            dict(id='speech', kind='voice', source='take', start=577, end=769, locked=True),
            dict(id='music', kind='music', source='bed', start=577, end=769, offset=577),
            dict(id='hit', kind='fx', source='bed', start=632, end=639, offset=632),
        ],
    )


def operation(doc, action, *ops, **extras):
    data = dict(action=action, version=doc['version'], **extras)
    if ops:
        data['ops'] = list(ops)
    return ld.apply(doc, data)


def get(doc, name):
    return next(item for item in doc['items'] if item['id'] == name)


def update(key, **fields):
    return {'op': 'set', 'id': key, 'fields': fields}


class LayerHistory(unittest.TestCase):
    def test_sparse_history_restores_order_after_add_delete_and_update(self):
        before = [dict(id=k, x=0) for k in 'abcd']
        after = [dict(id=k, x=int(k == 'c')) for k in 'becdf']
        step = json.loads(json.dumps(ld._delta(before, after)))
        self.assertEqual([x[1]['id'] for x in step['before']], ['a', 'c'])
        self.assertEqual(ld._restore(before, step, 'after'), after)
        self.assertEqual(ld._restore(after, step, 'before'), before)

    def test_six_segment_repair_preserves_other_layers_and_survives_reload(self):
        initial = timeline()
        repair = operation(initial, 'edit', update('caption', y=868), update('music', gain=-6))
        self.assertEqual(get(repair, 'caption')['y'], 868)
        self.assertEqual(get(repair, 'music')['gain'], -6)
        self.assertEqual(get(repair, 'music')['protected'], ['gain'])
        untouched = lambda d: [i for i in d['items'] if i['id'] not in ('caption', 'music')]
        self.assertEqual(untouched(initial), untouched(repair))
        self.assertEqual(timeline(), initial)
        undo = operation(json.loads(json.dumps(repair)), 'undo')
        self.assertEqual(undo['items'], initial['items'])
        self.assertFalse(undo['canUndo'])
        self.assertTrue(undo['canRedo'])
        redo = operation(undo, 'redo')
        self.assertEqual(redo['items'], repair['items'])
        self.assertEqual(redo['version'], 4)
        divergent = operation(undo, 'edit', update('tag', x=366))
        self.assertFalse(divergent['canRedo'])
        with self.assertRaises(ValueError):
            operation(divergent, 'redo')

    def test_split_at_nonzero_source_offset(self):
        doc = timeline()
        after = operation(doc, 'edit', dict(op='split', id='v2', frame=632),
                          dict(op='split', id='music', frame=650))
        for old_id, point in [('v2', 632), ('music', 650)]:
            left = get(after, old_id)
            right = after['items'][after['items'].index(left) + 1]
            self.assertEqual((left['end'], right['start'], right['offset']), (point, point, point))
            self.assertEqual(right['end'], 769)
            self.assertNotEqual(right['id'], left['id'])
        self.assertEqual(operation(after, 'undo')['items'], doc['items'])
        for frame in [577, 769, 577.1, True, None]:
            with self.assertRaises(ValueError):
                operation(doc, 'edit', dict(op='split', id='v2', frame=frame))

    def test_trim_move_and_compound_cut(self):
        doc = timeline()
        # First operation overlaps the old v2, but the batch is valid.
        doc = operation(doc, 'edit', update('v1', end=580), update('v2', start=580))
        self.assertEqual(get(doc, 'v2')['offset'], 580)
        moved = operation(doc, 'edit', update('hit', start=630, end=637))
        self.assertEqual(get(moved, 'hit')['offset'], 632)
        retargeted = operation(moved, 'edit', update('hit', start=631, offset=820))
        self.assertEqual(get(retargeted, 'hit')['offset'], 820)
        with self.assertRaises(ValueError):
            operation(doc, 'edit', update('v1', end=700))
        with self.assertRaises(ValueError):
            operation(doc, 'edit', update('hit', offset=1454))

    def test_add_remove_lock_and_restore(self):
        doc = timeline()
        added = operation(doc, 'edit', dict(op='add', item=dict(kind='fx', source='bed',
                                                                start=632, end=680)))
        fx = added['items'][-1]
        self.assertEqual(fx['offset'], 0)
        self.assertIn('gain', fx['protected'])
        removed = operation(added, 'edit', dict(op='remove', id=fx['id']))
        self.assertEqual(removed['items'], doc['items'])
        self.assertEqual(operation(removed, 'undo')['items'], added['items'])
        for key in ['v2', 'speech']:
            with self.assertRaises(ValueError):
                operation(doc, 'edit', dict(op='remove', id=key))
        with self.assertRaises(ValueError):
            operation(doc, 'edit', update('speech', locked=False, hidden=True))
        unpinned = operation(doc, 'edit', update('speech', locked=False))
        self.assertFalse(get(unpinned, 'speech')['locked'])
        self.assertTrue(get(operation(unpinned, 'undo'), 'speech')['locked'])

    def test_history_limit(self):
        doc = timeline()
        for i in range(80):
            doc = operation(doc, 'edit', update('ring', x=500+i))
        self.assertEqual(len(doc['_undo']), 60)
        self.assertEqual(get(doc, 'ring')['x'], 579)


class Collaboration(unittest.TestCase):
    def test_accepted_proposal_merges_orthogonal_fields(self):
        original = timeline()
        pending = operation(original, 'propose', update('ring', x=930),
                            update('music', gain=-5), reason='调整圈线和音量')
        self.assertEqual(original['items'], pending['items'])
        self.assertFalse(pending['canUndo'])
        edited = operation(pending, 'edit', update('ring', y=354))
        proposal = edited['proposals'][0]
        self.assertFalse(proposal['conflicts'])
        accepted = operation(edited, 'accept', id=proposal['id'])
        self.assertFalse(accepted['proposals'])
        ring = get(accepted, 'ring')
        self.assertEqual((ring['x'], ring['y'], ring['protected']), (930, 354, ['y']))
        self.assertEqual(get(accepted, 'music')['gain'], -5)
        self.assertEqual(operation(accepted, 'undo')['items'], edited['items'])

    def test_changed_field_invalidates_the_whole_proposal_even_after_release(self):
        first = operation(timeline(), 'propose', update('ring', x=604), update('music', gain=-4))
        edit = operation(first, 'edit', update('ring', x=676))
        pid = first['proposals'][0]['id']
        self.assertTrue(edit['proposals'][0]['conflicts'])
        with self.assertRaises(ValueError):
            operation(edit, 'accept', id=pid)
        self.assertEqual(get(edit, 'music')['gain'], 0)
        release = operation(edit, 'edit', dict(op='release', id='ring', fields=['x']))
        self.assertEqual(get(release, 'ring')['protected'], [])
        self.assertEqual(get(operation(release, 'undo'), 'ring')['protected'], ['x'])
        with self.assertRaises(ValueError):
            operation(release, 'accept', id=pid)
        clean = operation(release, 'reject', id=pid)
        self.assertEqual(clean['items'], release['items'])
        again = operation(clean, 'propose', update('ring', x=604))
        self.assertFalse(again['proposals'][0]['conflicts'])

    def test_proposed_operations_never_unlock_or_override(self):
        doc = operation(timeline(), 'edit', update('ring', x=644))
        for op in (update('speech', locked=False),
                   dict(op='release', id='ring', fields=['x']),
                   dict(op='set', id='ring', fields={'protected': []}),
                   dict(op='set', id='ring', fields={'x': 2}, force=True)):
            with self.assertRaises(ValueError):
                operation(doc, 'propose', op)
        for op in (update('ring', x=645), update('speech', hidden=True),
                   dict(op='remove', id='ring'), dict(op='split', id='ring', frame=820)):
            with self.subTest(op=op):
                pending = operation(doc, 'propose', op)
                self.assertTrue(pending['proposals'][0]['conflicts'])
                with self.assertRaises(ValueError):
                    operation(pending, 'accept', id=pending['proposals'][0]['id'])
                self.assertEqual(doc['items'], pending['items'])

    def test_two_proposals_one_field_only_first_can_be_accepted(self):
        a = operation(timeline(), 'propose', update('music', gain=-3))
        b = operation(a, 'propose', update('music', gain=-1))
        c = operation(b, 'accept', id=b['proposals'][0]['id'])
        self.assertEqual(len(c['proposals']), 1)
        self.assertTrue(c['proposals'][0]['conflicts'])
        with self.assertRaises(ValueError):
            operation(c, 'accept', id=c['proposals'][0]['id'])
        self.assertEqual(get(c, 'music')['gain'], -3)

    def test_time_dependencies_and_new_collisions(self):
        doc = operation(timeline(), 'propose', update('hit', start=633))
        manual = operation(doc, 'edit', update('hit', end=646))
        self.assertTrue(manual['proposals'][0]['conflicts'])
        doc = operation(timeline(), 'propose', dict(op='add', item=dict(kind='caption',
                                                                       start=5, end=12)))
        manual = operation(doc, 'edit', dict(op='add', item=dict(kind='caption',
                                                                start=10, end=14)))
        self.assertTrue(manual['proposals'][0]['conflicts'])

    def test_agent_add_split_and_public_isolation(self):
        doc = operation(timeline(), 'propose', dict(op='add', item=dict(kind='label',
                                                                       start=5, end=12)),
                        dict(op='split', id='v1', frame=30))
        pub = ld.public(doc)
        self.assertNotIn('_base', pub['proposals'][0])
        self.assertNotIn('_undo', pub)
        self.assertNotIn('PRIVATE', json.dumps(pub))
        pub['proposals'][0]['ops'][0]['item']['text'] = '篡改'
        done = operation(doc, 'accept', id=pub['proposals'][0]['id'])
        self.assertEqual(len(done['items']), len(doc['items'])+2)
        self.assertNotEqual(done['items'][-1]['text'], '篡改')
        self.assertEqual(done['items'][-1]['protected'], [])
        self.assertEqual(operation(done, 'undo')['items'], doc['items'])


class Safety(unittest.TestCase):
    def test_malformed_inputs_and_stale_revisions(self):
        doc = timeline()
        for body in (None, [], {}, dict(version=True, action='edit', ops=[update('music', gain=1)]),
                     dict(version=0, action='edit', ops=[update('music', gain=1)]),
                     dict(version=1, action='edit', ops=[update('music', gain=1)], author='ai'),
                     dict(version=1, action='accept', id='../proposal'),
                     dict(version=1, action='undo')):
            with self.assertRaises(ValueError):
                ld.apply(doc, body)
        for op in (update('not_here', gain=2), update('music', gain=13),
                   update('music', gain=float('nan')), update('music', gain=False),
                   update('music', source='plate'), update('music', source='http://bad'),
                   update('caption', text='a\nb'), update('caption', text='a'*81),
                   update('caption', start=False), update('caption', size=1e90),
                   update('tag', accent='#123'), update('ring', color='red'),
                   update('ring', protected=[]), update('ring', x=2000),
                   update('ring', y=-1), update('ring', size=0), update('ring', start=864),
                   dict(op='add', item=dict(kind='voice', source='bed', start=1, end=20)),
                   dict(op='add', item=dict(kind='caption', id='tag', start=1, end=20)),
                   dict(op='add', item=dict(kind='music', source='bed', url='/etc/file', start=1, end=20)),
                   dict(op='add', item=dict(kind='music', source='bed', start=2)),
                   dict(op='release', id='caption', fields=['locked'])):
            with self.subTest(op=op):
                old = copy.deepcopy(doc)
                with self.assertRaises(ValueError):
                    operation(doc, 'edit', update('tag', x=16), op)
                self.assertEqual(old, doc)
