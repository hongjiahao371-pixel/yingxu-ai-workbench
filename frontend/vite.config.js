import {defineConfig} from 'vite';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here=path.dirname(fileURLToPath(import.meta.url));
const portFile=path.resolve(here,'../data/server.port');
let port=process.env.YINGXU_PORT;
if(!port){try{port=fs.readFileSync(portFile,'utf8').trim();}catch{}}
port=port||'9297';

export default defineConfig({server:{proxy:{'/api':'http://127.0.0.1:'+port}},build:{outDir:'../web',emptyOutDir:true}});
