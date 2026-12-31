import test from 'node:test';
import assert from 'node:assert/strict';
import {SIZES,mediaSources,readDrafts,updateDraft,cropRect,pan,fitTitle} from './cover-layout.js';

const draft=readDrafts().items['3:4'];

test('poster formats are independent of the film and inherit only once',()=>{
  assert.deepEqual(Object.values(SIZES),[[1080,1440],[1440,1080],[1920,1080]]);
  const initial=updateDraft(readDrafts(),{source:'asset:1',title:'测试',color:'#00ff44',zoom:2,x:.82});
  const second=updateDraft(initial,{},'4:3');
  assert.deepEqual(second.items['4:3'],initial.items['3:4']);
  const changed=updateDraft(second,{source:'export:2',title:'另一版',x:0});
  const third=updateDraft(changed,{frame:100},'16:9');
  const saved=readDrafts(JSON.parse(JSON.stringify(third)));
  assert.deepEqual(saved,third);
  assert.deepEqual(updateDraft(saved,{},'3:4').items['3:4'],initial.items['3:4']);
  assert.equal(saved.items['4:3'].title,'另一版');
  assert.equal(saved.items['4:3'].frame,0);
  assert.equal(saved.items['16:9'].frame,100);
});

test('malformed local settings cannot create invalid crop or style values',()=>{
  assert.deepEqual(readDrafts({ratio:'constructor'}),readDrafts());
  const item=readDrafts({items:{'3:4':{y:3,x:-1,position:'right',align:false,frame:-1,color:'bogus',zoom:NaN}}}).items['3:4'];
  assert.deepEqual(item,{...draft,x:0,y:1});
});

test('use current full renders first and exclude audio sources',()=>{
  const project={id:'a',width:3840,height:2160,revision:3,fps:30,
    exports:[{id:'x',revision:3,kind:'完整成片'},{id:'y',revision:3,kind:'片段预览'},{id:'z',revision:2,kind:'完整成片'}],
    assets:[{id:'p',kind:'image',media_url:'/asset/p'},{id:'a',kind:'audio',media_url:'/asset/a'}]};
  const before=JSON.stringify(project);
  const choices=mediaSources(project);
  assert.deepEqual(choices.map(x=>x.id),['export:x','export:y','export:z','asset:p']);
  assert.equal(choices[0].url,'/api/projects/a/exports/x');
  assert.equal(choices[2].stale,true);
  assert.equal(JSON.stringify(project),before);
});

test('pan is in displayed fractions and never exposes a black border',()=>{
  for(const [width,height] of [[3840,2160],[480,1280],[720,720]]){
    for(const [w,h] of Object.values(SIZES)){
      for(const zoom of [1,1.42,4]){
        const rect=cropRect(width,height,w,h,{...draft,zoom});
        assert.ok(Math.abs(rect.sw/rect.sh-w/h)<1e-8);
        for(const dx of [-100,0,.02,50]){
          const next=pan(draft,rect,{width,height},dx,-dx);
          const {sx,sy,sw,sh}=cropRect(width,height,w,h,{...draft,...next,zoom});
          assert.ok(sx>=0 && sy>=0 && sx+sw<=width+.001 && sy+sh<=height+.001);
          if(dx>0) assert.ok(sx<=rect.sx && sy>=rect.sy);
        }
      }
    }
  }
});

test('prefer a balanced wrap that keeps the emphasized phrase intact',()=>{
  const result=fitTitle({...draft,title:'今天测试效果？',emphasis:'测试效果'},1080,1440,(_,size)=>size);
  assert.deepEqual(result.rows.map(r=>r.glyphs.map(g=>g.c).join('')),['今天','测试效果？']);
});

test('Chinese and Latin titles shrink or wrap without dropping emphasis or content',()=>{
  for(const [w,h] of Object.values(SIZES)){
    assert.equal(fitTitle(draft,w,h,()=>1),null);
    for(const title of ['我在家里\n测试 AI','连续拍摄视频分享了我们的制作经验和画面效果。','日'.repeat(90)]){
      const emphasis=title.slice(-3).trim();
      const result=fitTitle({...draft,title,emphasis,scale:150},w,h,(_,size)=>size);
      const glyphs=result.rows.flatMap(row=>row.glyphs);
      assert.equal(glyphs.map(g=>g.c).join(''),title.replace('\n',''));
      assert.ok(result.height<=h*.43 && result.rows.every(r=>r.width<=w*.86));
      assert.equal(glyphs.slice(-emphasis.length).every(g=>g.marked),true);
    }
  }
});
