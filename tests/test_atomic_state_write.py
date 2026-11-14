import json,threading
import pytest
from backend import core


def locked(code=32):
    exc=PermissionError('file temporarily held by a reader');exc.winerror=code;return exc


def test_temporary_windows_reader_retries_only_atomic_replace(tmp_path,monkeypatch):
    p=tmp_path/'state.json';core.write_json(p,{'old':True});replace=core.os.replace;attempts=[];sleeps=[]
    def retry(src,dst):
        attempts.append(str(src))
        if len(attempts)<4:
            assert json.loads(p.read_text('utf8'))=={'old':True}
            raise locked(5)
        return replace(src,dst)
    monkeypatch.setattr(core.os,'replace',retry);monkeypatch.setattr(core.time,'sleep',sleeps.append)
    core.write_json(p,{'new':'完整记录'})
    assert json.loads(p.read_text('utf8'))=={'new':'完整记录'}
    assert len(attempts)==4 and len(set(attempts))==1 and len(sleeps)==3
    assert not list(tmp_path.glob('*.tmp'))


def test_persistent_lock_is_bounded_and_retains_previous_commit(tmp_path,monkeypatch):
    p=tmp_path/'state.json';core.write_json(p,{'old':True});attempts=[]
    def fail(*args):attempts.append(args);raise locked()
    monkeypatch.setattr(core.os,'replace',fail);monkeypatch.setattr(core.time,'sleep',lambda _:None)
    with pytest.raises(PermissionError):core.write_json(p,{'new':True})
    assert len(attempts)==9 and json.loads(p.read_text('utf8'))=={'old':True}
    assert not list(tmp_path.glob('*.tmp'))


def test_unrelated_errors_are_not_retried(tmp_path,monkeypatch):
    monkeypatch.setattr(core.time,'sleep',lambda _:pytest.fail('must not retry unrelated errors'))
    def fail(*args):raise OSError('disk failure')
    monkeypatch.setattr(core.os,'replace',fail)
    with pytest.raises(OSError):core.write_json(tmp_path/'state.json',{'new':True})
    assert not list(tmp_path.glob('*.tmp'))


def test_parallel_writers_have_independent_temps_and_valid_final_record(tmp_path,monkeypatch):
    p=tmp_path/'state.json';barrier=threading.Barrier(2);replace=core.os.replace;paths=[];errors=[];local=threading.local()
    def together(src,dst):
        paths.append(str(src))
        # Synchronize the first attempts only. A Windows sharing retry may run
        # after the other writer has already finished, so it cannot rejoin.
        if not getattr(local,'arrived',False):
            local.arrived=True;barrier.wait(timeout=5)
        return replace(src,dst)
    monkeypatch.setattr(core.os,'replace',together)
    def write(value):
        try:core.write_json(p,{'value':value,'payload':'x'*10000})
        except Exception as exc:errors.append(exc)
    threads=[threading.Thread(target=write,args=(i,)) for i in (1,2)]
    for t in threads:t.start()
    for t in threads:t.join(timeout=10)
    assert not errors and len(set(paths))==2
    assert json.loads(p.read_text('utf8'))['value'] in (1,2)
    assert not list(tmp_path.glob('*.tmp'))


def test_invalid_json_does_not_touch_existing_or_unrelated_temp(tmp_path):
    p=tmp_path/'state.json';core.write_json(p,{'old':True})
    unrelated=tmp_path/'state.json.tmp';unrelated.write_text('another process','utf8')
    with pytest.raises(ValueError):core.write_json(p,{'invalid':float('nan')})
    assert json.loads(p.read_text('utf8'))=={'old':True}
    assert unrelated.read_text('utf8')=='another process'
