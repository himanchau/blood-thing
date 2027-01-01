// Exercise the bundled web page parser against synthetic playlists only.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
const page=readFileSync(new URL('../receiver/x.html',import.meta.url),'utf8')
const source=page.split('<script>')[1].split('async function play()')[0]
const base='https://video.twimg.com/amplify_video/123'
const path='/amplify_video/123/vid/avc1/0/3000/640x360/'
const manifest='#EXTM3U\n#EXT-X-STREAM-INF:RESOLUTION=640x360,CODECS="mp4a.40.2,avc1.4d401f"\n/amplify_video/123/pl/avc1/640x360/fixture.m3u8'
const list='#EXTM3U\n#EXT-X-MAP:URI="'+path+'init.mp4"\n#EXTINF:3.0,\n'+path+'vid.m4s\n#EXT-X-ENDLIST'
async function parse(master,variant) {
  const urls=[]
  const ctx={URL,Blob,document:{querySelector(){}},fetch:async url=>{
    urls.push(url.href)
    return new Response(urls.length===1?master:variant)
  }}
  const select=vm.runInNewContext(source+'\nselect',ctx)
  return select(new URL(base+'/pl/test.m3u8'))
}
const ok=await parse(manifest,list)
assert.equal(ok.codec,'avc1.4d401f')
assert.equal(ok.fragments.length,2)
assert.equal(ok.fragments[1].href,'https://video.twimg.com'+path+'vid.m4s')
for(const bad of ['#EXT-X-KEY:METHOD=AES-128\n'+list,list.replace('#EXT-X-ENDLIST',''),
  list.replace(path,'https://other.invalid'+path),list.replace('123','124'),
  list.replace('.m4s','.m4s?token=bad'),list.replace('vid.m4s','../../alternate.m4s'),
  list.replace('#EXTINF:3.0,','#EXT-X-KEY:METHOD=SAMPLE-AES')]){
  await assert.rejects(parse(manifest,bad))
}
await assert.rejects(parse(manifest.replace('/amplify','https://other.invalid/amplify'),list))
console.log('X public playlist checks passed')
